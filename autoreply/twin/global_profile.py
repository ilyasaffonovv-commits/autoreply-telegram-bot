from __future__ import annotations

"""GLOBAL PROFILE — measurable model of how Owner writes, across all contacts.

Computed once from the style dataset, cached in TwinStore, and injected into the
generation prompt so the model reproduces real length / burst / slang / casing /
punctuation habits instead of generic AI prose.
"""

import json
import re
import statistics
from dataclasses import dataclass, asdict, field
from typing import Any

_WORD_RE = re.compile(r"[а-яёa-zA-Z0-9]+")
_PROF_RE = re.compile(r"(?iu)\b(бля\w*|блэт|сук[аиуеёи]\w*|нах\w*|похуй|пизд\w*|ху[йяеё]\w*|ебан\w*|ёбан\w*|заеб\w*|ебал\w*|пох\b|нах\b)\b")
_EMOJI_RE = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F1E0-\U0001F1FF\U00002190-\U000021FF\U00002B00-\U00002BFF]")
_STOP = {
    "и", "в", "не", "на", "я", "что", "то", "а", "с", "по", "как", "это", "но",
    "он", "к", "у", "же", "за", "бы", "от", "так", "вот", "да", "ну", "ты", "мне",
    "меня", "тебя", "там", "тут", "уже", "если", "или", "мы", "они", "их", "его",
}
_SLANG_CANON = {
    "че", "чё", "чо", "щас", "ща", "норм", "хз", "кек", "лол", "ахах", "ахаха",
    "ору", "збс", "кста", "мб", "нзч", "спс", "пон", "ясн", "жиза", "имба", "го",
    "бля", "блин", "короче", "типа", "вроде", "походу", "чекни", "лан", "мда",
}


@dataclass
class GlobalProfile:
    samples: int = 0
    avg_len: float = 0.0
    median_len: float = 0.0
    p90_len: float = 0.0
    short_share: float = 0.0            # <= 15 chars
    one_word_share: float = 0.0
    profanity_rate: float = 0.0         # share of messages with profanity
    emoji_rate: float = 0.0             # share of messages with any emoji
    lowercase_start_rate: float = 0.0
    no_end_punct_rate: float = 0.0      # ends without . ! ? … )
    ellipsis_rate: float = 0.0
    multi_question_rate: float = 0.0
    avg_burst: float = 1.0             # avg consecutive messages per turn
    burst_share: float = 0.0           # turns with >= 2 messages
    top_words: list[str] = field(default_factory=list)
    top_slang: list[str] = field(default_factory=list)
    openers: list[str] = field(default_factory=list)

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def from_json(cls, raw: str | None) -> "GlobalProfile":
        if not raw:
            return cls()
        try:
            d = json.loads(raw)
        except (ValueError, TypeError):
            return cls()
        allowed = set(cls.__dataclass_fields__)  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in d.items() if k in allowed})

    def prompt_block(self) -> str:
        if not self.samples:
            return ""
        bits = [
            "КАК ПИШЕТ ВЛАДЕЛЕЦ (реальная статистика, держись её):",
            f"- обычная длина сообщения ~{int(self.median_len)} символов "
            f"(среднее {int(self.avg_len)}), {self.short_share:.0%} совсем короткие",
            f"- {self.one_word_share:.0%} ответов — одно слово",
            f"- часто несколько сообщений подряд ({self.burst_share:.0%} реплик разбиты, "
            f"в среднем {self.avg_burst:.1f} сообщения)" if self.burst_share >= 0.15
            else "- обычно одно сообщение за раз",
            f"- мат в {self.profanity_rate:.0%} сообщений — не вставляй в каждое, но и не стерильно",
            f"- эмодзи почти нет ({self.emoji_rate:.0%})" if self.emoji_rate < 0.15
            else f"- эмодзи в {self.emoji_rate:.0%} сообщений",
            f"- часто с маленькой буквы ({self.lowercase_start_rate:.0%}) и без точки в конце "
            f"({self.no_end_punct_rate:.0%})",
        ]
        if self.top_slang:
            bits.append("- характерные слова: " + ", ".join(self.top_slang[:10]))
        if self.openers:
            bits.append("- частые начала: " + ", ".join(self.openers[:6]))
        return "\n".join(b for b in bits if b)


def _msg_features(m: str) -> dict[str, Any]:
    s = m.strip()
    end = s[-1:] if s else ""
    return {
        "len": len(s),
        "one_word": len(s.split()) == 1,
        "short": len(s) <= 15,
        "prof": bool(_PROF_RE.search(s)),
        "emoji": bool(_EMOJI_RE.search(s)),
        "low": bool(s) and s[0].islower(),
        "no_end": end not in {".", "!", "?", "…", ")"},
        "ellipsis": "..." in s or "…" in s,
        "mq": s.count("?") >= 2,
        "first": (s.split()[0].lower() if s.split() else ""),
    }


def compute_global_profile(messages: list[str], turns: list[list[str]] | None = None) -> GlobalProfile:
    msgs = [re.sub(r"\s+", " ", (x or "")).strip() for x in messages]
    msgs = [x for x in msgs if x]
    if not msgs:
        return GlobalProfile()
    feats = [_msg_features(x) for x in msgs]
    n = len(feats)
    lens = sorted(f["len"] for f in feats)

    words: dict[str, int] = {}
    slang: dict[str, int] = {}
    openers: dict[str, int] = {}
    for f, m in zip(feats, msgs):
        for w in _WORD_RE.findall(m.lower()):
            if w in _SLANG_CANON:
                slang[w] = slang.get(w, 0) + 1
            if len(w) > 2 and w not in _STOP:
                words[w] = words.get(w, 0) + 1
        if f["first"]:
            openers[f["first"]] = openers.get(f["first"], 0) + 1

    gp = GlobalProfile(
        samples=n,
        avg_len=round(statistics.mean(lens), 1),
        median_len=round(statistics.median(lens), 1),
        p90_len=float(lens[min(n - 1, int(n * 0.9))]),
        short_share=round(sum(f["short"] for f in feats) / n, 3),
        one_word_share=round(sum(f["one_word"] for f in feats) / n, 3),
        profanity_rate=round(sum(f["prof"] for f in feats) / n, 3),
        emoji_rate=round(sum(f["emoji"] for f in feats) / n, 3),
        lowercase_start_rate=round(sum(f["low"] for f in feats) / n, 3),
        no_end_punct_rate=round(sum(f["no_end"] for f in feats) / n, 3),
        ellipsis_rate=round(sum(f["ellipsis"] for f in feats) / n, 3),
        multi_question_rate=round(sum(f["mq"] for f in feats) / n, 3),
        top_words=[w for w, _ in sorted(words.items(), key=lambda kv: -kv[1])[:25]],
        top_slang=[w for w, _ in sorted(slang.items(), key=lambda kv: -kv[1])[:15]],
        openers=[w for w, _ in sorted(openers.items(), key=lambda kv: -kv[1])[:10]],
    )
    if turns:
        sizes = [len([m for m in t if (m or "").strip()]) for t in turns if t]
        sizes = [s for s in sizes if s]
        if sizes:
            gp.avg_burst = round(statistics.mean(sizes), 2)
            gp.burst_share = round(sum(1 for s in sizes if s >= 2) / len(sizes), 3)
    return gp
