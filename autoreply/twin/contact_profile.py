from __future__ import annotations

"""Per-contact personality / relationship model.

Owner does not talk to everyone the same way. Each contact carries its own model
of the relationship. Fields are intentionally close to the concept doc so the
control panel can show them 1:1.
"""

import json
import re
from dataclasses import dataclass, field, asdict
from typing import Any

from ..style import usable_line

Relationship = str  # "stranger" | "acquaintance" | "friend" | "close" | "family" | "ex" | "work"

_PROFANITY_RE = re.compile(r"(?iu)\b(бля\w*|блэт|сук[аиуе]|нах\w*|пизд\w*|ху[йяе]\w*|ебан\w*|ёбан\w*|заеб\w*)\b")
_EMOJI_RE = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F1E0-\U0001F1FF]")
_SLANG = {
    "че", "чё", "щас", "ща", "норм", "хз", "кек", "лол", "ахах", "ору", "бро",
    "збс", "кста", "мб", "нзч", "спс", "пон", "ясн", "жиза", "имба", "го", "чекни",
}


@dataclass
class ContactProfile:
    contact_key: str = ""            # normalized name or "id:<tg_id>"
    tg_id: int | None = None
    title: str = ""
    relationship: Relationship = "acquaintance"
    tone: str = "street"            # street | soft | close | dry | family (reuse business.py registers)
    formality: float = 0.3          # 0 = very informal, 1 = formal
    humour: float = 0.5             # how much banter/sarcasm to expect
    profanity: float = 0.0          # rate of profane messages (0..1)
    avg_msg_len: float = 40.0       # characters
    burst_rate: float = 0.2         # fraction of turns that are multi-message bursts
    reply_rate: float = 0.9         # fraction of their messages Owner actually answers
    topics: list[str] = field(default_factory=list)
    inside_jokes: list[str] = field(default_factory=list)
    common_phrases: list[str] = field(default_factory=list)
    boundaries: list[str] = field(default_factory=list)  # e.g. "без бро", "бате без мата"
    sample_count: int = 0

    # ---- serialization -------------------------------------------------
    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def from_json(cls, raw: str | None) -> "ContactProfile":
        if not raw:
            return cls()
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            return cls()
        return cls.from_dict(data)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ContactProfile":
        allowed = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in (data or {}).items() if k in allowed})

    # ---- prompt ------------------------------------------------------
    def prompt_block(self) -> str:
        bits = [
            f"Контакт: {self.title or self.contact_key} — {self.relationship}, тон {self.tone}.",
            f"Обычная длина его/твоих реплик ~{int(self.avg_msg_len)} символов, "
            f"{'часто несколько сообщений подряд' if self.burst_rate >= 0.35 else 'обычно одно сообщение'}.",
        ]
        if self.profanity >= 0.25:
            bits.append("мат в этом чате нормален")
        elif self.tone in {"soft", "close", "family"}:
            bits.append("без мата и без «бро»")
        if self.topics:
            bits.append("частые темы: " + ", ".join(self.topics[:6]))
        if self.inside_jokes:
            bits.append("свои шутки: " + "; ".join(self.inside_jokes[:4]))
        if self.common_phrases:
            bits.append("характерные фразы: " + "; ".join(self.common_phrases[:5]))
        if self.boundaries:
            bits.append("границы: " + "; ".join(self.boundaries[:5]))
        return "\n".join(bits)


def _norm_key(name: str) -> str:
    return re.sub(r"\s+", " ", (name or "").strip().lower())


def build_profile_from_turns(
    contact_key: str,
    title: str,
    turns: list[tuple[str, str]],
    tg_id: int | None = None,
) -> ContactProfile:
    """Derive a ContactProfile from (speaker, text) turns.

    speaker == "owner" (or "я") marks Owner's own messages; everything else is
    the contact. We measure Owner's side for length/burst/profanity/slang and
    the contact's side for topics/phrases.
    """
    mine: list[str] = []
    theirs: list[str] = []
    for speaker, text in turns:
        t = re.sub(r"\s+", " ", (text or "")).strip()
        if not t:
            continue
        if speaker in {"owner", "я", "me"}:
            mine.append(t)
        else:
            theirs.append(t)

    prof = ContactProfile(contact_key=_norm_key(contact_key) or _norm_key(title), tg_id=tg_id, title=title or contact_key)
    prof.sample_count = len(mine)
    if mine:
        prof.avg_msg_len = round(sum(len(x) for x in mine) / len(mine), 1)
        prof.profanity = round(sum(1 for x in mine if _PROFANITY_RE.search(x)) / len(mine), 3)
        # a rough burst proxy: consecutive short mine-lines
        short = sum(1 for x in mine if len(x) <= 25)
        prof.burst_rate = round(short / len(mine), 3)
        emoji = sum(1 for x in mine if _EMOJI_RE.search(x)) / len(mine)
        prof.humour = round(min(1.0, 0.3 + emoji + sum(1 for x in mine if "))" in x or "ахах" in x.lower()) / max(1, len(mine))), 3)
        toks: dict[str, int] = {}
        for x in mine:
            for w in re.findall(r"[а-яёa-z]+", x.lower()):
                if w in _SLANG:
                    toks[w] = toks.get(w, 0) + 1
        prof.common_phrases = [w for w, _ in sorted(toks.items(), key=lambda kv: -kv[1])[:6]]
        if prof.profanity >= 0.2:
            prof.tone = "street"
        elif prof.avg_msg_len > 90:
            prof.formality = 0.55
    # relationship / tone hints — only from Owner's own side, and needs repetition
    mine_blob = " ".join(mine).lower()
    theirs_blob = " ".join(theirs).lower()
    close_hits = len(re.findall(r"(люблю тебя|скучаю|целую|малыш|зайка|котик мой|солнышко)", mine_blob))
    fam_hits = len(re.findall(r"\b(пап|батя|мам|сынок|доча)\b", mine_blob + " " + theirs_blob))
    if close_hits >= 2 and not re.search(r"\b(пап|мам|батя)\b", theirs_blob):
        prof.relationship, prof.tone = "close", "close"
        prof.boundaries.append("тепло, без пацанского тона")
    elif fam_hits >= 2:
        prof.relationship, prof.tone = "family", "family"
        prof.boundaries.append("бате без мата")
    elif prof.profanity >= 0.06 or "бро" in prof.common_phrases:
        prof.relationship = "friend"
    # topics
    blob = mine_blob + " " + theirs_blob
    for tag, rx in (
        ("дота", r"дот|катк|ммр|mmr|рейтинг"),
        ("работа", r"работ|смена|проект|съёмк|съемк"),
        ("прогулки", r"гулят|встрет|погнали|выйдем"),
        ("игры", r"майн|гта|кс\b|катка"),
    ):
        if re.search(rx, blob):
            prof.topics.append(tag)
    return prof
