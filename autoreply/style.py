from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterable

from .storage import Store

SKIP_RE = re.compile(
    r"("
    r"не вручную|само пришло|я бот|да больше текста|чем могу помочь|"
    r"/start|/dryrun|chatgpt|чат.?гпт|chat gpt|нейросет|автоответ|"
    r"\bollama\b|\bgrok\b|\bqwen\b|ассистент|языков\w+\s+модел|"
    r"память дыряв"
    r")",
    re.IGNORECASE,
)
TOKEN_RE = re.compile(r"[a-zа-яё]{2,}", re.IGNORECASE)


def normalize_line(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def usable_line(text: str) -> bool:
    line = normalize_line(text)
    if len(line) < 3 or len(line) > 90:
        return False
    if SKIP_RE.search(line):
        return False
    if line.startswith("/"):
        return False
    if line.startswith("["):
        return False
    if "http://" in line.lower() or "https://" in line.lower():
        return False
    return True


def _pick_examples(samples: list[str], avg: float) -> list[str]:
    ranked = sorted(samples, key=lambda s: abs(len(s) - avg))
    out: list[str] = []
    seen: set[str] = set()
    for line in ranked:
        key = line.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(line)
        if len(out) >= 8:
            break
    return out


def build_style_card(lines: Iterable[str]) -> str:
    samples = [normalize_line(x) for x in lines if usable_line(x)]
    if len(samples) < 3:
        return (
            "Пиши коротко и разговорно, как в личке, не как поддержка. "
            "Без канцелярита и без «помощника»."
        )
    avg = sum(len(s) for s in samples) / len(samples)
    lower = sum(1 for s in samples if s[:1].islower()) / len(samples)
    emoji = sum(1 for s in samples if re.search(r"[\U0001F300-\U0001FAFF]", s)) / len(samples)
    tokens: dict[str, int] = {}
    for s in samples:
        for tok in TOKEN_RE.findall(s.lower()):
            if tok in {"че", "чё", "лол", "бля", "ну", "ок", "ща", "короче", "кста", "хз", "ахах", "ахаха"}:
                tokens[tok] = tokens.get(tok, 0) + 1
    slang = [w for w, _ in sorted(tokens.items(), key=lambda kv: -kv[1])[:6]]
    examples = _pick_examples(samples, avg)
    parts = [
        "Копируй МАНЕРУ владельца: коротко, по-свойски, без вежливого ассистента.",
        f"Обычная длина ~{int(avg)} символов, 1 фраза, редко 2.",
        "Не объясняй технологии и не упоминай ChatGPT/ботов.",
    ]
    if lower >= 0.4:
        parts.append("Часто с маленькой буквы, без точки в конце.")
    if emoji < 0.25:
        parts.append("Эмодзи почти не ставит.")
    if slang:
        parts.append("Его слова: " + ", ".join(slang) + ".")
    parts.append("Примеры его реплик:")
    parts.extend(f"- {e}" for e in examples)
    head = [p for p in parts if not p.startswith("-") and p != "Примеры его реплик:"]
    tail = [p for p in parts if p.startswith("-") or p == "Примеры его реплик:"]
    return " ".join(head) + "\n" + "\n".join(tail)


DATA_DIR = Path(__file__).resolve().parent.parent / "data"
STYLE_CARD_VER = "3"


def history_style_card(data_dir: Path | str | None = None) -> str:
    """Карточка из настоящей истории (экспорт Telegram: профиль на ~19 тыс. сообщений и живые реплики).
    Не учится на ответах самого бота: в БД роль assistant содержит и его автоответы."""
    data = Path(data_dir) if data_dir else DATA_DIR
    prof_path = data / "twin_global_profile.json"
    if not prof_path.exists():
        return ""
    try:
        gp = json.loads(prof_path.read_text(encoding="utf-8"))
    except ValueError:
        return ""
    median = int(gp.get("median_len") or 16)
    slang = [w for w in (gp.get("top_slang") or []) if w not in {"ну", "лол"}][:8]
    parts = [
        "Копируй МАНЕРУ владельца: коротко, по-свойски, без вежливого ассистента.",
        f"Типичная реплика ~{median} символов, чаще 1 фраза, каждый пятый ответ вообще одно слово.",
    ]
    if float(gp.get("lowercase_start_rate") or 0) < 0.35:
        parts.append("Обычно с заглавной буквы.")
    if float(gp.get("no_end_punct_rate") or 0) > 0.6:
        parts.append("Без точки в конце.")
    if float(gp.get("emoji_rate") or 0) < 0.1:
        parts.append("Эмодзи почти не ставит.")
    parts.append(
        "Мат часть его речи, примерно в 1 ответе из 10, как междометие или усиление по делу, "
        "разными словами, а не чтобы послать человека."
    )
    if slang:
        parts.append("Его слова: " + ", ".join(slang) + ". С «ну» начинает редко.")
    parts.append("Не объясняй технологии и не упоминай ChatGPT/ботов.")
    # Примеров в карточке нет нарочно: модель копирует их дословно в чужие темы («ты тоже прелесть» везде).
    # Подходящие под сообщение живые реплики приходят отдельным блоком из fewshot.py.
    return " ".join(parts)


def refresh_style_card(store: Store, owner_id: int) -> str:
    card = history_style_card()
    if card:
        store.set_setting("style_card", card)
        store.set_setting("style_card_ver", STYLE_CARD_VER)
        return card
    lines = store.voice_lines(limit=400)
    if owner_id:
        for row in store.owner_outgoing(owner_id, limit=250):
            lines.append(row)
    card = build_style_card(lines)
    store.set_setting("style_card", card)
    store.set_setting("style_samples", str(len([x for x in lines if usable_line(x)])))
    return card
