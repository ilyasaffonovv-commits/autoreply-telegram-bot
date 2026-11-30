from __future__ import annotations

import hashlib
import json
import re
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Iterable

from .memory import infer_close, pick_snippets
from .style import usable_line
from .storage import Store


def read_export_text(path: Path) -> str:
    data = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def flatten_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                parts.append(str(item.get("text") or ""))
        return "".join(parts)
    return ""


def iter_owner_lines(payload: Any, owner_id: int) -> Iterable[str]:
    chats = payload
    if isinstance(payload, dict):
        chats = ((payload.get("chats") or {}).get("list")) or payload.get("chats") or []
        if isinstance(chats, dict):
            chats = chats.get("list") or []
    if not isinstance(chats, list):
        return
    for chat in chats:
        if not isinstance(chat, dict):
            continue
        if str(chat.get("type") or "") not in {"personal_chat", "private", ""}:
            if chat.get("type") and "group" in str(chat.get("type")):
                continue
        for msg in chat.get("messages") or []:
            if not isinstance(msg, dict):
                continue
            if msg.get("type") and msg.get("type") != "message":
                continue
            fid = str(msg.get("from_id") or "")
            if owner_id and str(owner_id) not in fid:
                continue
            text = flatten_text(msg.get("text"))
            if usable_line(text):
                yield text.strip()


def find_result_json(root: Path) -> Path | None:
    if root.is_file() and root.name.lower() == "result.json":
        return root
    if not root.is_dir():
        return None
    direct = root / "result.json"
    if direct.is_file():
        return direct
    for path in root.rglob("result.json"):
        if path.is_file():
            return path
    return None


def find_html_exports(root: Path) -> list[Path]:
    if root.is_file() and root.name.lower().startswith("messages") and root.suffix.lower() == ".html":
        return [root]
    if not root.is_dir():
        return []
    files = [p for p in root.rglob("messages*.html") if p.is_file()]
    files.sort()
    return files


class _TelegramHtml(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[tuple[str, str]] = []
        self._in_from = False
        self._in_text = False
        self._from_buf = ""
        self._text_buf = ""
        self._last_from = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        cls = " ".join(str(v or "") for k, v in attrs if k == "class")
        if tag == "div" and "from_name" in cls.split():
            self._in_from = True
            self._from_buf = ""
        elif tag == "div" and "text" in cls.split() and "text-info" not in cls:
            self._in_text = True
            self._text_buf = ""

    def handle_endtag(self, tag: str) -> None:
        if tag != "div":
            return
        if self._in_from:
            self._in_from = False
            name = " ".join(unescape(self._from_buf).split())
            if name:
                self._last_from = name
        elif self._in_text:
            self._in_text = False
            text = " ".join(unescape(self._text_buf).split())
            if text:
                self.rows.append((self._last_from, text))

    def handle_data(self, data: str) -> None:
        if self._in_from:
            self._from_buf += data
        elif self._in_text:
            self._text_buf += data


def parse_html_messages(path: Path) -> list[tuple[str, str]]:
    raw = read_export_text(path)
    parser = _TelegramHtml()
    parser.feed(raw)
    parser.close()
    return parser.rows


def _norm_name(name: str) -> str:
    return re.sub(r"\s+", " ", (name or "")).strip().lower()


def guess_html_owner(rows_by_file: list[list[tuple[str, str]]], extra_names: list[str]) -> set[str]:
    wanted = {_norm_name(n) for n in extra_names if n}
    wanted.update({"autoreply", "owner"})
    hits: dict[str, int] = {}
    for rows in rows_by_file:
        seen = {_norm_name(name) for name, _ in rows if name}
        for name in seen:
            if not name:
                continue
            hits[name] = hits.get(name, 0) + 1
    owners = {name for name in hits if name in wanted or any(w and w in name for w in wanted)}
    if owners:
        return owners
    if hits:
        best = max(hits.items(), key=lambda kv: kv[1])[0]
        return {best}
    return set()


def _peer_from_rows(rows: list[tuple[str, str]], owners: set[str]) -> tuple[str, str]:
    counts: dict[str, int] = {}
    display: dict[str, str] = {}
    for name, _ in rows:
        key = _norm_name(name)
        if not key or key in owners:
            continue
        counts[key] = counts.get(key, 0) + 1
        display.setdefault(key, name.strip())
    if not counts:
        return "", ""
    key = max(counts.items(), key=lambda kv: kv[1])[0]
    return key, display.get(key, key)


def _snippets(rows: list[tuple[str, str]], owners: set[str]) -> list[str]:
    return pick_snippets(rows, owners, limit=20)


def _folder_title(path: Path) -> str:
    name = path.parent.name.replace("_", " ").strip()
    if not name or re.match(r"(?i)chat[_\s]?\d+$", name) or name.lower() in {"chats", "messages"}:
        return ""
    return name


def import_html_export(
    store: Store,
    files: list[Path],
    extra_names: list[str],
    max_voice: int = 800,
) -> dict[str, int]:
    parsed = [parse_html_messages(path) for path in files]
    owners = guess_html_owner(parsed, extra_names)
    added = 0
    contacts = 0
    seen: set[str] = set()
    for path, rows in zip(files, parsed):
        peer_key, peer_title = _peer_from_rows(rows, owners)
        folder = _folder_title(path)
        if not peer_key and folder:
            peer_key, peer_title = _norm_name(folder), folder
        elif folder and not peer_title:
            peer_title = folder
        snips = _snippets(rows, owners)
        if (peer_key or peer_title) and len(snips) >= 2:
            if infer_close(rows):
                snips = ["флаг: близкий контакт, не пацанский тон"] + snips
            store.upsert_contact_memory(peer_key or _norm_name(peer_title), peer_title or peer_key, snips)
            contacts += 1
        if added >= max_voice:
            continue
        for name, text in rows:
            if owners and _norm_name(name) not in owners:
                continue
            if not usable_line(text):
                continue
            key = text.strip()[:180]
            if key in seen:
                continue
            seen.add(key)
            store.add_voice(text.strip(), source="export_html")
            added += 1
            if added >= max_voice:
                break
    return {"added": added, "file": len(files), "contacts": contacts}


def _json_chats(payload: Any) -> list[dict[str, Any]]:
    chats = payload
    if isinstance(payload, dict):
        chats = ((payload.get("chats") or {}).get("list")) or payload.get("chats") or []
        if isinstance(chats, dict):
            chats = chats.get("list") or []
    return chats if isinstance(chats, list) else []


def import_telegram_export(store: Store, path: Path, owner_id: int) -> dict[str, int]:
    raw = json.loads(read_export_text(path))
    added = 0
    contacts = 0
    seen: set[str] = set()
    owner_tag = f"user{owner_id}" if owner_id else ""
    for chat in _json_chats(raw):
        if not isinstance(chat, dict):
            continue
        ctype = str(chat.get("type") or "")
        if ctype and "group" in ctype:
            continue
        title = str(chat.get("name") or chat.get("title") or "").strip()
        tg_id = chat.get("id")
        try:
            tg_id_i = int(tg_id) if tg_id is not None else None
        except (TypeError, ValueError):
            tg_id_i = None
        rows: list[tuple[str, str]] = []
        for msg in chat.get("messages") or []:
            if not isinstance(msg, dict) or (msg.get("type") and msg.get("type") != "message"):
                continue
            text = flatten_text(msg.get("text")).strip()
            if not text:
                continue
            fid = str(msg.get("from_id") or "")
            from_name = str(msg.get("from") or "")
            is_owner = bool(owner_id and str(owner_id) in fid) or (owner_tag and owner_tag in fid)
            rows.append(("owner" if is_owner else (from_name or title or "они"), text))
            if is_owner and usable_line(text) and added < 800:
                key = text[:180]
                if key not in seen:
                    seen.add(key)
                    store.add_voice(text, source="export")
                    added += 1
        snips = pick_snippets(rows, {"owner"}, limit=20)
        if infer_close(rows):
            snips = ["флаг: близкий контакт, не пацанский тон"] + snips
        if title and len(snips) >= 2:
            store.upsert_contact_memory(_norm_name(title), title, snips, tg_id=tg_id_i)
            contacts += 1
    return {"added": added, "file": 1, "contacts": contacts}


def import_any(store: Store, root: Path, owner_id: int, extra_names: list[str] | None = None) -> dict[str, int]:
    extra = list(extra_names or [])
    json_path = find_result_json(root)
    if json_path:
        return import_telegram_export(store, json_path, owner_id)
    html_files = find_html_exports(root)
    if html_files:
        return import_html_export(store, html_files, extra)
    return {"added": 0, "file": 0}


def import_stickers(store: Store, root: Path, telegram: Any, owner_id: int, limit: int = 40) -> dict[str, int]:
    if not owner_id or telegram is None:
        return {"added": 0, "file": 0}
    files: list[Path] = []
    if root.is_dir():
        for ext in ("*.webp", "*.tgs", "*.webm"):
            files.extend(p for p in root.rglob(ext) if p.is_file())
    added = 0
    scanned = 0
    for path in files:
        scanned += 1
        try:
            data = path.read_bytes()
        except OSError:
            continue
        if len(data) < 32 or len(data) > 512_000:
            continue
        sha = hashlib.sha256(data).hexdigest()
        if store.has_sticker_sha(sha):
            continue
        try:
            sent = telegram.send_sticker(owner_id, data, filename=path.name)
        except Exception:
            continue
        sticker = (sent or {}).get("sticker") or {}
        file_id = sticker.get("file_id")
        if not file_id:
            continue
        store.add_sticker(
            file_id,
            unique_id=sticker.get("file_unique_id"),
            emoji=sticker.get("emoji"),
            source="export",
            sha=sha,
        )
        mid = (sent or {}).get("message_id")
        if mid:
            try:
                telegram.delete_message(owner_id, int(mid))
            except Exception:
                pass
        added += 1
        if added >= limit:
            break
    return {"added": added, "file": scanned}
