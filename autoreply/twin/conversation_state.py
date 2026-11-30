from __future__ import annotations

"""CONVERSATION STATE — a structured, evolving view of the current dialog.

Not a transcript: a small set of signals the decision + content stages actually
need. Updated on every incoming / outgoing event and persisted per chat.
"""

import json
import re
import time
from dataclasses import dataclass, field, asdict
from typing import Any

_Q_RE = re.compile(r"[?？]")
_Q_WORD_RE = re.compile(
    r"(?iu)\b(почему|зачем|как|что|чё|че|кто|где|когда|скольк|сможешь|можешь|будешь|"
    r"придёшь|придешь|дома|свободен|не хочешь|во сколько|ты как|как ты)\b"
)
_PLAN_RE = re.compile(
    r"(?iu)\b(давай|го\b|погнали|встрет|увидимся|созвон|перезвон|наберу|скинь|"
    r"договорил|в \d{1,2}([:.]\d{2})?\b|завтра|сегодня вечером|на выходных|потом|позже)\b"
)
_AGREE_RE = re.compile(r"(?iu)\b(договорились|окей давай|идёт|по рукам|ну давай|хорошо давай|лан давай)\b")
_CLOSE_RE = re.compile(
    r"(?iu)^(ок|окей|спс|спасибо|лан|ладно|пон|понял|всё|все|давай|до связи|"
    r"споки|пока|добро|ясно|ща|\+)[.!)\s]*$"
)
_TOPIC_MAP = (
    ("дота", r"(?iu)дот|катк|ммр|mmr|рейтинг|пик|герой|ранкед|калибр"),
    ("работа", r"(?iu)работ|смена|проект|съёмк|съемк|заказ|клиент"),
    ("встреча", r"(?iu)встрет|погуля|выйдем|увидимся|заеду|подъеду|бар\b|кафе"),
    ("игры", r"(?iu)майн|гта|кс\b|катка|игра|каточку"),
    ("деньги", r"(?iu)деньг|денег|перевод|долг|занять|оплат|скинь \d"),
    ("отношения", r"(?iu)девушк|парень|скучаю|люблю|обид|поссор|ревну"),
    ("здоровье", r"(?iu)болею|заболел|температур|врач|таблет|устал|не спал"),
)


def _topic_of(text: str) -> str:
    for name, rx in _TOPIC_MAP:
        if re.search(rx, text or ""):
            return name
    return ""


@dataclass
class ConversationState:
    chat_id: int = 0
    contact_key: str = ""
    current_topic: str = ""
    recent_topics: list[str] = field(default_factory=list)
    open_questions: list[str] = field(default_factory=list)      # their unanswered questions
    answered_questions: list[str] = field(default_factory=list)
    pending_plans: list[str] = field(default_factory=list)
    known_agreements: list[str] = field(default_factory=list)
    who_wrote_last: str = "none"        # owner | them | none
    who_expects_reply: str = "none"     # owner | them | none
    active: bool = True
    last_event_ts: float = 0.0
    last_incoming_ts: float = 0.0
    last_owner_ts: float = 0.0
    takeover_until: float = 0.0

    # ---- serialization ----
    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def from_json(cls, raw: str | None) -> "ConversationState":
        if not raw:
            return cls()
        try:
            d = json.loads(raw)
        except (ValueError, TypeError):
            return cls()
        allowed = set(cls.__dataclass_fields__)  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in d.items() if k in allowed})

    # ---- updates ----
    _CLOSER_WORDS = {
        "ок", "окей", "спс", "спасибо", "лан", "ладно", "пон", "понял", "всё",
        "все", "пока", "споки", "добро", "ясно", "хорошо", "+", "ну",
        "до", "связи", "бб", "ok", "давай",
    }

    def _is_closer(self, text: str) -> bool:
        words = re.findall(r"[а-яёa-z+]+", (text or "").lower())
        if not words or len(words) > 3:
            return False
        return all(w in self._CLOSER_WORDS for w in words)

    def _push_topic(self, text: str) -> None:
        t = _topic_of(text)
        if not t:
            return
        if t != self.current_topic:
            if self.current_topic:
                self.recent_topics = ([self.current_topic] + self.recent_topics)[:5]
            self.current_topic = t

    def update_incoming(self, text: str, ts: float | None = None) -> None:
        ts = ts if ts is not None else time.time()
        t = re.sub(r"\s+", " ", (text or "")).strip()
        self.who_wrote_last = "them"
        self.who_expects_reply = "owner"
        self.active = True
        self.last_event_ts = ts
        self.last_incoming_ts = ts
        if not t:
            return
        self._push_topic(t)
        if (_Q_RE.search(t) or _Q_WORD_RE.search(t)) and not _CLOSE_RE.match(t):
            q = t[:140]
            if q not in self.open_questions:
                self.open_questions = (self.open_questions + [q])[-4:]
        if _PLAN_RE.search(t):
            p = t[:140]
            if p not in self.pending_plans:
                self.pending_plans = (self.pending_plans + [p])[-4:]
        if _AGREE_RE.search(t):
            self.known_agreements = (self.known_agreements + [t[:140]])[-4:]
        if self._is_closer(t):
            self.active = False
            self.who_expects_reply = "none"

    def update_owner(self, text: str, ts: float | None = None) -> None:
        ts = ts if ts is not None else time.time()
        t = re.sub(r"\s+", " ", (text or "")).strip()
        self.who_wrote_last = "owner"
        self.last_event_ts = ts
        self.last_owner_ts = ts
        # my reply answers their open questions
        if self.open_questions:
            self.answered_questions = (self.answered_questions + self.open_questions)[-6:]
            self.open_questions = []
        self.who_expects_reply = "them" if (_Q_RE.search(t) or _Q_WORD_RE.search(t)) else "none"
        if t:
            self._push_topic(t)
            if _AGREE_RE.search(t):
                self.known_agreements = (self.known_agreements + [t[:140]])[-4:]

    def note_takeover(self, until_ts: float) -> None:
        self.takeover_until = max(self.takeover_until, until_ts)

    # ---- derived ----
    def idle_sec(self, now: float | None = None) -> float:
        now = now if now is not None else time.time()
        return max(0.0, now - self.last_event_ts) if self.last_event_ts else 0.0

    def looks_finished(self, now: float | None = None) -> bool:
        if not self.active:
            return True
        return self.idle_sec(now) > 6 * 3600

    def prompt_block(self) -> str:
        bits: list[str] = []
        if self.current_topic:
            extra = f" (недавно: {', '.join(self.recent_topics[:2])})" if self.recent_topics else ""
            bits.append(f"тема сейчас: {self.current_topic}{extra}")
        if self.open_questions:
            bits.append("он(а) спросил и ждёт ответа: " + " | ".join(self.open_questions[:2]))
        if self.pending_plans:
            bits.append("на повестке план: " + " | ".join(self.pending_plans[:2]))
        if self.known_agreements:
            bits.append("уже договорились: " + " | ".join(self.known_agreements[:2]))
        if self.who_wrote_last == "owner":
            bits.append("последним писал ты — новое сообщение может не требовать ответа")
        if self.looks_finished():
            bits.append("разговор скорее закончен")
        if not bits:
            return ""
        return "СОСТОЯНИЕ ДИАЛОГА:\n" + "\n".join(f"- {b}" for b in bits)
