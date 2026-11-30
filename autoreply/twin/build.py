from __future__ import annotations

"""One-shot builders: export -> style dataset, GLOBAL PROFILE, CONTACT PROFILES,
retrieval corpus. Results are persisted (jsonl files + TwinStore).
"""

import json
import re
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .dataset import iter_export_dialogs, Dialog
from .global_profile import compute_global_profile, GlobalProfile
from .contact_profile import build_profile_from_turns
from .retrieval import ExampleRetriever, StyleExample
from .store import TwinStore

_JUNK_RE = re.compile(r"(?i)^\s*($|\(файл|\(фото|\(видео|sticker|voice message|<)")


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def _usable(text: str) -> bool:
    t = _clean(text)
    if len(t) < 1 or len(t) > 600:
        return False
    if _JUNK_RE.search(t):
        return False
    if t.startswith("http://") or t.startswith("https://"):
        return False
    return True


_BURST_GAP = 240.0  # seconds; larger gap between my own messages => new turn


def _samples_from_dialog(d: Dialog) -> list[dict[str, Any]]:
    """context (their last messages) -> reply (Owner's burst)."""
    out: list[dict[str, Any]] = []

    if d.messages:
        by_mid = {m.get("mid"): m for m in d.messages if m.get("mid") is not None}
        ctx: list[str] = []
        run: list[str] = []
        last_ts = 0.0
        first_reply_to = None

        def flush() -> None:
            nonlocal run, first_reply_to
            if run:
                context = list(ctx[-4:])
                tgt = by_mid.get(first_reply_to) if first_reply_to else None
                if tgt and _usable(tgt["text"]) and _clean(tgt["text"]) not in context:
                    context = [f"(в ответ на) {_clean(tgt['text'])}"] + context
                if context:
                    out.append({
                        "contact_key": d.key, "contact_title": d.title,
                        "context": context, "reply": list(run),
                        "msg_count": len(run), "char_len": sum(len(x) for x in run),
                    })
            run = []
            first_reply_to = None

        for m in d.messages:
            t = _clean(m["text"])
            if not _usable(t):
                continue
            if m["speaker"] == "owner":
                if run and m["ts"] and last_ts and (m["ts"] - last_ts) > _BURST_GAP:
                    flush()
                if not run:
                    first_reply_to = m.get("reply_to")
                run.append(t)
                last_ts = m["ts"] or last_ts
            else:
                flush()
                ctx.append(t)
                ctx[:] = ctx[-6:]
                last_ts = m["ts"] or last_ts
        flush()
        return out

    # fallback: HTML export (no timestamps)
    ctx = []
    run = []

    def flush2() -> None:
        nonlocal run
        if run and ctx:
            out.append({
                "contact_key": d.key, "contact_title": d.title,
                "context": ctx[-4:], "reply": list(run),
                "msg_count": len(run), "char_len": sum(len(x) for x in run),
            })
        run = []

    for speaker, text in d.turns:
        t = _clean(text)
        if not _usable(t):
            continue
        if speaker == "owner":
            run.append(t)
        else:
            flush2()
            ctx.append(t)
            ctx[:] = ctx[-6:]
    flush2()
    return out


def build_all(
    root: Path | str,
    twin: TwinStore,
    owner_id: int,
    owner_names: list[str] | None = None,
    data_dir: Path | str | None = None,
    min_contact_msgs: int = 40,
    max_contacts: int = 25,
) -> dict[str, Any]:
    root = Path(root)
    data_dir = Path(data_dir) if data_dir else root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    source, dialogs = iter_export_dialogs(root, owner_id, owner_names)
    if not dialogs:
        return {"source": "none", "samples": 0}

    all_owner_msgs: list[str] = []
    all_owner_turns: list[list[str]] = []
    samples: list[dict[str, Any]] = []
    retr = ExampleRetriever()

    for d in dialogs:
        om = [m for m in d.owner_messages() if _usable(m)]
        all_owner_msgs.extend(om)
        all_owner_turns.extend(g for g in d.owner_turn_groups() if g)
        for s in _samples_from_dialog(d):
            samples.append(s)
            retr.add(" / ".join(s["context"][-2:]), "\n".join(s["reply"]), contact_key=d.key)

    gp = compute_global_profile(all_owner_msgs, all_owner_turns)
    twin.conn.execute(
        "INSERT INTO twin_settings(key,value) VALUES('global_profile',?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (gp.to_json(),),
    )

    # contact profiles: pilot = dialogs with enough owner history
    ranked = sorted(dialogs, key=lambda d: len(d.owner_messages()), reverse=True)
    built = 0
    for d in ranked:
        n = len([m for m in d.owner_messages() if _usable(m)])
        if n < min_contact_msgs or built >= max_contacts:
            continue
        prof = build_profile_from_turns(d.key, d.title, d.turns, tg_id=d.tg_id)
        # enrich reply_rate: owner turns / their turns
        their = sum(1 for s, _ in d.turns if s != "owner")
        oturns = len(d.owner_turn_groups())
        prof.reply_rate = round(min(1.0, oturns / their), 3) if their else 0.9
        twin.save_profile(prof)
        built += 1

    # persist artifacts
    (data_dir / "twin_dataset.jsonl").write_text(
        "\n".join(json.dumps(s, ensure_ascii=False) for s in samples), encoding="utf-8"
    )
    (data_dir / "twin_examples.jsonl").write_text(
        "\n".join(
            json.dumps({"context": e.context, "reply": e.reply, "contact_key": e.contact_key}, ensure_ascii=False)
            for e in retr.examples
        ),
        encoding="utf-8",
    )
    (data_dir / "twin_global_profile.json").write_text(
        json.dumps(asdict(gp), ensure_ascii=False, indent=2), encoding="utf-8"
    )

    return {
        "source": source,
        "dialogs": len(dialogs),
        "samples": len(samples),
        "owner_messages": len(all_owner_msgs),
        "contact_profiles": built,
        "global_profile": asdict(gp),
        "retriever_size": len(retr.examples),
    }


def load_global_profile(twin: TwinStore) -> GlobalProfile:
    row = twin.conn.execute("SELECT value FROM twin_settings WHERE key='global_profile'").fetchone()
    return GlobalProfile.from_json(row["value"] if row else None)


def load_retriever(data_dir: Path | str) -> ExampleRetriever:
    path = Path(data_dir) / "twin_examples.jsonl"
    r = ExampleRetriever()
    if not path.exists():
        return r
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        ctx = d.get("context") or []
        r.add(" / ".join(ctx[-2:]) if isinstance(ctx, list) else str(ctx), d.get("reply") or "", contact_key=d.get("contact_key") or "")
    return r


def load_dataset(data_dir: Path | str) -> list[dict[str, Any]]:
    path = Path(data_dir) / "twin_dataset.jsonl"
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out
