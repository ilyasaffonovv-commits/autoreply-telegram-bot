from __future__ import annotations

"""STYLE DATASET builder.

Turns an official Telegram export (JSON `result.json` or HTML `messages*.html`)
into a local dataset of Owner's turns with per-message features. We never "fix"
his grammar — the typos, casing and punctuation ARE the model.

Do NOT feed tdata here. Only the official Desktop export (Settings -> Advanced
-> Export Telegram data -> JSON, personal chats). See STATE.md.
"""

import json
import re
from dataclasses import dataclass, asdict, field
from pathlib import Path
from typing import Any, Iterable

from ..import_tg import (
    read_export_text,
    flatten_text,
    find_result_json,
    find_html_exports,
    parse_html_messages,
    guess_html_owner,
    _json_chats,
    _norm_name,
)
from .contact_profile import build_profile_from_turns, ContactProfile

_WORD_RE = re.compile(r"[а-яёa-z0-9]+", re.IGNORECASE)
_PROF_RE = re.compile(r"(?iu)\b(бля\w*|сук[аиуе]|нах\w*|пизд\w*|ху[йяе]\w*|ебан\w*|ёбан\w*)\b")
_EMOJI_RE = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F1E0-\U0001F1FF]")
_SLANG = {
    "че", "чё", "щас", "ща", "норм", "хз", "кек", "лол", "ахах", "ору", "бро",
    "збс", "кста", "мб", "нзч", "спс", "пон", "ясн", "жиза", "имба", "го",
}
_COMMON_TYPOS = {"щас", "че", "чо", "тя", "тя", "ток", "скок", "апасно", "пасиб", "ниче", "тока"}


@dataclass
class StyleSample:
    contact_key: str
    contact_title: str
    context: list[str] = field(default_factory=list)   # preceding contact messages
    reply: list[str] = field(default_factory=list)     # Owner's consecutive messages (one turn)
    # features of the reply turn:
    char_len: int = 0
    msg_count: int = 1
    words: int = 0
    has_profanity: bool = False
    emoji_count: int = 0
    lowercase_start: bool = False
    trailing_punct: str = ""
    slang: list[str] = field(default_factory=list)
    typos: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _features(msgs: list[str]) -> dict[str, Any]:
    joined = " ".join(msgs)
    words = _WORD_RE.findall(joined.lower())
    return {
        "char_len": sum(len(m) for m in msgs),
        "msg_count": len(msgs),
        "words": len(words),
        "has_profanity": bool(_PROF_RE.search(joined)),
        "emoji_count": len(_EMOJI_RE.findall(joined)),
        "lowercase_start": bool(msgs) and msgs[0][:1].islower(),
        "trailing_punct": (msgs[-1].strip()[-1:] if msgs and msgs[-1].strip() and msgs[-1].strip()[-1] in ".!?)…" else ""),
        "slang": sorted({w for w in words if w in _SLANG}),
        "typos": sorted({w for w in words if w in _COMMON_TYPOS}),
    }


def _samples_from_turns(contact_key: str, title: str, turns: list[tuple[str, str]]) -> list[StyleSample]:
    out: list[StyleSample] = []
    ctx: list[str] = []
    run: list[str] = []

    def flush() -> None:
        nonlocal run, ctx
        if run:
            f = _features(run)
            out.append(StyleSample(
                contact_key=contact_key, contact_title=title,
                context=ctx[-4:], reply=list(run), **f,
            ))
            run = []

    for speaker, text in turns:
        t = re.sub(r"\s+", " ", text or "").strip()
        if not t:
            continue
        if speaker in {"owner", "я", "me"}:
            run.append(t)
        else:
            flush()
            ctx.append(t)
            ctx = ctx[-6:]
    flush()
    return out


def _msgs_from_json_chat(chat: dict[str, Any], owner_id: int) -> list[dict[str, Any]]:
    """Rich per-message rows: speaker/text/ts/mid/reply_to/peer_id."""
    owner_tag = f"user{owner_id}" if owner_id else ""
    out: list[dict[str, Any]] = []
    for msg in chat.get("messages") or []:
        if not isinstance(msg, dict) or (msg.get("type") and msg.get("type") != "message"):
            continue
        text = flatten_text(msg.get("text")).strip()
        if not text:
            continue
        fid = str(msg.get("from_id") or "")
        is_owner = bool(owner_id and str(owner_id) in fid) or (owner_tag and owner_tag in fid)
        try:
            ts = float(msg.get("date_unixtime") or 0)
        except (TypeError, ValueError):
            ts = 0.0
        out.append({
            "speaker": "owner" if is_owner else "them",
            "from": str(msg.get("from") or "они"),
            "from_id": fid,
            "text": text,
            "ts": ts,
            "mid": msg.get("id"),
            "reply_to": msg.get("reply_to_message_id"),
        })
    return out


def _turns_from_json_chat(chat: dict[str, Any], owner_id: int) -> list[tuple[str, str]]:
    return [(m["speaker"], m["text"]) for m in _msgs_from_json_chat(chat, owner_id)]


@dataclass
class Dialog:
    key: str
    title: str
    tg_id: int | None
    turns: list[tuple[str, str]]  # (speaker, text); speaker "owner" == Owner
    messages: list[dict[str, Any]] | None = None  # rich rows (JSON export only)
    peer_id: str = ""             # "userXXXX" of the contact (JSON export only)

    def owner_messages(self) -> list[str]:
        return [t for s, t in self.turns if s == "owner" and (t or "").strip()]

    def owner_turn_groups(self, gap: float = 240.0) -> list[list[str]]:
        """Consecutive owner messages = one burst; a > gap seconds pause (JSON
        only) also splits. Any non-owner message splits."""
        groups: list[list[str]] = []
        run: list[str] = []
        rows = self.messages or [{"speaker": s, "text": t, "ts": 0.0} for s, t in self.turns]
        last_ts = 0.0
        for m in rows:
            s, t, ts = m["speaker"], (m["text"] or "").strip(), m.get("ts") or 0.0
            if s == "owner" and t:
                if run and ts and last_ts and (ts - last_ts) > gap:
                    groups.append(run)
                    run = []
                run.append(t)
                last_ts = ts or last_ts
            elif run:
                groups.append(run)
                run = []
                last_ts = ts or last_ts
            else:
                last_ts = ts or last_ts
        if run:
            groups.append(run)
        return groups


def iter_export_dialogs(
    root: Path | str, owner_id: int, owner_names: Iterable[str] | None = None
) -> tuple[str, list[Dialog]]:
    """Parse the export once into normalized (speaker, text) dialogs."""
    root = Path(root)
    json_path = find_result_json(root)
    if json_path:
        raw = json.loads(read_export_text(json_path))
        out: list[Dialog] = []
        for chat in _json_chats(raw):
            if not isinstance(chat, dict):
                continue
            ctype = str(chat.get("type") or "")
            if "group" in ctype or ctype == "saved_messages":
                continue
            title = str(chat.get("name") or chat.get("title") or "").strip()
            if not title:
                continue
            tg_id = chat.get("id")
            try:
                tg_id = int(tg_id) if tg_id is not None else None
            except (TypeError, ValueError):
                tg_id = None
            rich = _msgs_from_json_chat(chat, owner_id)
            peer_id = next((m["from_id"] for m in rich if m["speaker"] == "them" and m["from_id"]), "")
            d = Dialog(
                _norm_name(title), title, tg_id,
                [(m["speaker"], m["text"]) for m in rich],
                messages=rich, peer_id=peer_id,
            )
            out.append(d)
        return f"json:{json_path.name}", out

    html_files = find_html_exports(root)
    if html_files:
        parsed = [parse_html_messages(p) for p in html_files]
        owners = guess_html_owner(parsed, list(owner_names or []))
        out = []
        for path, rows in zip(html_files, parsed):
            title = path.parent.name.replace("_", " ").strip()
            turns = [("owner" if _norm_name(name) in owners else "them", text) for name, text in rows]
            out.append(Dialog(_norm_name(title), title, None, turns))
        return f"html:{len(html_files)} files", out

    return "none", []


@dataclass
class DatasetResult:
    samples: list[StyleSample] = field(default_factory=list)
    profiles: list[ContactProfile] = field(default_factory=list)
    chats: int = 0
    source: str = ""

    def summary(self) -> dict[str, Any]:
        turns = len(self.samples)
        return {
            "source": self.source,
            "chats": self.chats,
            "reply_turns": turns,
            "profiles": len(self.profiles),
            "avg_reply_len": round(sum(s.char_len for s in self.samples) / turns, 1) if turns else 0.0,
            "burst_turns": sum(1 for s in self.samples if s.msg_count > 1),
            "profane_turns": sum(1 for s in self.samples if s.has_profanity),
        }


def build_dataset(root: Path | str, owner_id: int, owner_names: Iterable[str] | None = None) -> DatasetResult:
    root = Path(root)
    res = DatasetResult()
    json_path = find_result_json(root)
    if json_path:
        res.source = f"json:{json_path.name}"
        raw = json.loads(read_export_text(json_path))
        for chat in _json_chats(raw):
            if not isinstance(chat, dict):
                continue
            if "group" in str(chat.get("type") or ""):
                continue
            title = str(chat.get("name") or chat.get("title") or "").strip()
            if not title:
                continue
            key = _norm_name(title)
            tg_id = chat.get("id")
            try:
                tg_id = int(tg_id) if tg_id is not None else None
            except (TypeError, ValueError):
                tg_id = None
            turns = _turns_from_json_chat(chat, owner_id)
            samples = _samples_from_turns(key, title, turns)
            if not samples:
                continue
            res.chats += 1
            res.samples.extend(samples)
            res.profiles.append(build_profile_from_turns(key, title, turns, tg_id=tg_id))
        return res

    html_files = find_html_exports(root)
    if html_files:
        res.source = f"html:{len(html_files)} files"
        parsed = [parse_html_messages(p) for p in html_files]
        owners = guess_html_owner(parsed, list(owner_names or []))
        for path, rows in zip(html_files, parsed):
            title = path.parent.name.replace("_", " ").strip()
            key = _norm_name(title)
            turns = [
                ("owner" if _norm_name(name) in owners else name, text)
                for name, text in rows
            ]
            samples = _samples_from_turns(key, title, turns)
            if not samples:
                continue
            res.chats += 1
            res.samples.extend(samples)
            res.profiles.append(build_profile_from_turns(key, title, turns))
        return res

    res.source = "none"
    return res
