"""Числа, по которым видно, насколько ответы бота похожи на то, как пишет сам владелец.

Чистые функции без сети и без БД: их использует замер на реальных переписках (eval/twin_eval.py) и тесты.
Одна «реплика» = список пузырей (отдельных сообщений подряд), как в twin_dataset.jsonl.
"""
from __future__ import annotations

import re
import statistics
from collections import Counter
from typing import Iterable, Sequence

MAT_RE = re.compile(
    r"(?i)\b(бля\w*|блять|нахуй|нахер|хуй\w*|хуе\w*|хуя\w*|пизд\w*|ебан\w*|еба\w*|ёб\w*|сука|сук\w*|пиздец|нихуя\w*|заеб\w*|охуе\w*)\b"
)
EMOJI_RE = re.compile("[\U0001F300-\U0001FAFF☀-➿]")
# пустые заглушки, которыми модель закрывает любой разговор
FILLERS = frozenset(
    {
        "бывает", "ну бывает", "жиза", "ну жиза", "жесть", "жесть конечно", "по факту", "типа того", "типа да",
        "ну это база", "это база", "ну да", "ну ты даешь", "ну ты даёшь", "понятно", "ясно", "ну норм", "норм тогда",
        "да точно", "пойдет", "пойдёт", "ну ок", "окей",
    }
)
_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)


def bubbles(reply: str | Sequence[str]) -> list[str]:
    """Реплика -> пузыри. Строка режется по переводам строк и « / » (так пузыри показаны в примерах)."""
    if isinstance(reply, str):
        parts = re.split(r"\n|\s+/\s+", reply)
    else:
        parts = [str(p) for p in reply]
    return [p.strip() for p in parts if p and p.strip()]


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", _PUNCT_RE.sub("", (text or "").lower())).strip()


def is_filler(bubble: str) -> bool:
    return norm(bubble) in FILLERS


def _share(flags: Iterable[bool]) -> float:
    flags = list(flags)
    return round(sum(1 for f in flags if f) / len(flags), 3) if flags else 0.0


def profile(replies: Sequence[str | Sequence[str]]) -> dict[str, float]:
    """Сводка стиля по набору реплик (каждая — строка или список пузырей)."""
    groups = [bubbles(r) for r in replies]
    groups = [g for g in groups if g]
    flat = [b for g in groups for b in g]
    if not flat:
        return {"replies": 0}
    lens = [len(b) for b in flat]
    totals = [sum(len(b) for b in g) for g in groups]
    whole = Counter(norm(" ".join(g)) for g in groups)
    return {
        "replies": len(groups),
        "bubbles": len(flat),
        "bubbles_per_reply": round(len(flat) / len(groups), 2),
        "multi_share": _share(len(g) > 1 for g in groups),
        "bubble_len_median": float(statistics.median(lens)),
        "reply_len_median": float(statistics.median(totals)),
        "lower_start_share": _share(b[:1].islower() for b in flat),
        "period_end_share": _share(b.endswith(".") and not b.endswith("..") for b in flat),
        "question_share": _share("?" in b for b in flat),
        "comma_share": _share("," in b for b in flat),
        "mat_share": _share(bool(MAT_RE.search(b)) for b in flat),
        "emoji_share": _share(bool(EMOJI_RE.search(b)) for b in flat),
        "filler_share": _share(is_filler(b) for b in flat),
        "top_reply_share": round(whole.most_common(1)[0][1] / len(groups), 3),
        "distinct_share": round(len(whole) / len(groups), 3),
    }


# что считаем «слишком не похоже»: (метрика, максимально допустимое отклонение от его реальных цифр)
TOLERANCE = {
    "bubbles_per_reply": 0.9,
    "multi_share": 0.30,
    "bubble_len_median": 14.0,
    "period_end_share": 0.08,
    "filler_share": 0.12,
}


def gaps(real: dict[str, float], bot: dict[str, float]) -> dict[str, float]:
    """Отклонение бота от владелец по метрикам из TOLERANCE (положительное = бот больше)."""
    return {k: round(float(bot.get(k, 0)) - float(real.get(k, 0)), 3) for k in TOLERANCE}


def too_far(real: dict[str, float], bot: dict[str, float]) -> list[str]:
    g = gaps(real, bot)
    return [k for k, tol in TOLERANCE.items() if abs(g[k]) > tol]


def report(real: dict[str, float], bot: dict[str, float]) -> str:
    keys = [
        "replies", "bubbles_per_reply", "multi_share", "bubble_len_median", "reply_len_median", "lower_start_share",
        "period_end_share", "question_share", "comma_share", "mat_share", "emoji_share", "filler_share",
        "top_reply_share", "distinct_share",
    ]
    lines = [f"{'метрика':<20}{'владелец':>9}{'бот':>9}"]
    for k in keys:
        lines.append(f"{k:<20}{real.get(k, 0):>9}{bot.get(k, 0):>9}")
    far = too_far(real, bot)
    lines.append("далеко от владелец: " + (", ".join(far) if far else "нет"))
    return "\n".join(lines)
