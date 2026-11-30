from __future__ import annotations

import re
from typing import Iterable

JUNK_RE = re.compile(
    r"("
    r"я\s+бот|ты\s+бот|память дыряв|дырявая память|"
    r"давай без этого|не в этом чате|"
    r"не вручную|само пришло|автоответ|нейросет|"
    r"chatgpt|чат.?гпт|ollama|qwen|as an ai|"
    r"модель недоступна|invalid_image|whisper"
    r")",
    re.IGNORECASE,
)
CLOSE_RE = re.compile(
    r"(люблю|скучаю|целую|кис+|малыш|зай|котик мой|обнимаю|хорошая моя)",
    re.IGNORECASE,
)


def is_junk_line(text: str) -> bool:
    t = (text or "").strip()
    if len(t) < 2:
        return True
    return bool(JUNK_RE.search(t))


def pick_snippets(rows: list[tuple[str, str]], owner_keys: set[str], limit: int = 20) -> list[str]:
    clean: list[str] = []
    seen: set[str] = set()
    for name, text in rows:
        t = re.sub(r"\s+", " ", (text or "")).strip()
        if is_junk_line(t) or len(t) > 240:
            continue
        key = t.lower()[:80]
        if key in seen:
            continue
        seen.add(key)
        who = "я" if (name or "").strip().lower() in owner_keys else "они"
        if name == "owner":
            who = "я"
        clean.append(f"{who}: {t[:140]}")
    if len(clean) <= limit:
        return clean
    head, tail = 6, 8
    mid_n = max(4, limit - head - tail)
    mid_at = max(0, len(clean) // 2 - mid_n // 2)
    picked = clean[:head] + clean[mid_at : mid_at + mid_n] + clean[-tail:]
    out: list[str] = []
    seen2: set[str] = set()
    for line in picked:
        if line in seen2:
            continue
        seen2.add(line)
        out.append(line)
        if len(out) >= limit:
            break
    return out


def infer_close(rows: Iterable[tuple[str, str]]) -> bool:
    blob = " ".join(t for _, t in rows)
    return bool(CLOSE_RE.search(blob))


FACT_PATTERNS = [
    (re.compile(r"(?i)я из ([а-яёa-z\-]{3,24})(?:\s|$|[.,!?])"), "они из {}"),
    (re.compile(r"(?i)мне (\d{1,2})\s*(?:год|лет)"), "им {} лет"),
    (re.compile(r"(?i)меня зовут ([а-яёa-z]{2,20})"), "их зовут {}"),
    (re.compile(r"(?i)я живу в ([а-яёa-z\-]{2,24})"), "живут в {}"),
]


def extract_facts(text: str) -> list[str]:
    t = (text or "").strip()
    t = re.sub(r"^\[.*?\]\s*", "", t)
    t = t.replace("[переслали] ", "")
    if len(t) < 3 or t.startswith("("):
        return []
    out: list[str] = []
    for rx, tmpl in FACT_PATTERNS:
        m = rx.search(t)
        if m:
            out.append(tmpl.format(m.group(1).strip()))
    low = t.lower()
    if re.search(r"(?i)\b(дота|доту|дотку|dota)\b", low):
        out.append("тема: дота")
    if re.search(r"(?i)\bлион", low) or re.search(r"(?i)\blion\b", low):
        out.append("играет на лионе")
    if re.search(r"(?i)\b(работаю|на работе|с работы|на смене)\b", low):
        out.append("работа в теме")
    if re.search(r"(?i)\b(встречаемся|моя девушка|мой парень)\b", low):
        out.append("есть отношения")
    return out[:4]


def topic_hint(history: list[dict]) -> str:
    blob = " ".join(str(m.get("content") or "") for m in history if m.get("role") == "user")[-500:].lower()
    tags: list[str] = []
    if re.search(r"дот|катк|лион|шаман|рейтинг|фул.?стак|duo|дуо", blob):
        tags.append("дота, не путай с работой и прогулками")
    if re.search(r"таро|гадай|расклад", blob):
        tags.append("таро")
    if re.search(r"работ|смен", blob):
        tags.append("работа")
    if re.search(r"гулят|встрет", blob):
        tags.append("встречи — не обещай точное время")
    if not tags:
        return ""
    return "тема сейчас: " + ", ".join(tags) + ". не сбрасывай ни с того ни с сего."
