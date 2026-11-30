from __future__ import annotations

import re

TELEGRAM_TEXT_LIMIT = 4096
MAX_BUBBLES = 4
BUBBLE_MAX_CHARS = 60
_SENT_RE = re.compile(r"(?<=[.!])\s+|(?<=\))\s+(?=[А-Яа-яA-Za-z])")
_AIISH_RE = re.compile(r"(?i)если серьезно|просто так|лучше пока|бродяга|респект|по-своему")


def burst_chat(text: str, *, fortune: bool = False) -> list[str]:
    raw = (text or "").strip()
    if not raw:
        return []
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    if fortune:
        return ["\n".join(lines[:6])] if lines else []
    # Он пишет пачкой коротких сообщений (60% его ответов — 2-4 пузыря, медиана пузыря 16 символов), в том числе
    # с вопросом: «Привет привет / Как ты? / Как самочувствие?». Точку в конце пузыря он не ставит.
    bubbles = [re.sub(r"(?<!\.)\.$", "", ln) for ln in lines]
    if (
        2 <= len(bubbles) <= MAX_BUBBLES
        and all(1 <= len(x) <= BUBBLE_MAX_CHARS for x in bubbles)
        and not any(_AIISH_RE.search(x) for x in bubbles)
    ):
        return bubbles
    if any("?" in x or "？" in x for x in lines):
        return [" ".join(lines)] if lines else []
    bits = [b.strip() for b in _SENT_RE.split(raw) if b.strip()]
    if any("?" in b or "？" in b for b in bits):
        bits = []
    if (
        2 <= len(bits) <= 3
        and all(3 <= len(b) <= 50 for b in bits)
        and not any(_AIISH_RE.search(b) for b in bits)
    ):
        return bits[:3]
    mid = re.split(r"\s+(?=ща\b)", raw, maxsplit=1)
    if (
        len(mid) == 2
        and 3 <= len(mid[0]) <= 42
        and 3 <= len(mid[1]) <= 55
        and "\n" not in raw
    ):
        return [mid[0].strip(), mid[1].strip()]
    return [raw]


def split_message(text: str, limit: int = TELEGRAM_TEXT_LIMIT) -> list[str]:
    if text is None:
        return []
    text = text.replace("\x00", "")
    if not text:
        return []
    if limit < 32:
        raise ValueError("limit too small")
    parts: list[str] = []
    rest = text
    while rest:
        if len(rest) <= limit:
            parts.append(rest)
            break
        window = rest[:limit]
        cut = -1
        for sep in ("\n\n", "\n", " "):
            pos = window.rfind(sep)
            if pos >= limit // 5:
                if sep == " ":
                    cut = pos
                elif sep == "\n":
                    cut = pos + 1
                else:
                    cut = pos + 2
                break
        if cut <= 0:
            cut = limit
        chunk = rest[:cut].rstrip()
        rest = rest[cut:].lstrip()
        if chunk:
            parts.append(chunk)
        elif not rest:
            break
    return parts
