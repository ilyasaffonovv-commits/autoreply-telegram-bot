from __future__ import annotations

"""RETRIEVAL of real examples.

Before generating, find the most similar real SITUATIONS from Owner's history:
how he answered this person before, and how he answered similar messages from
similar people. Real messages are used as style/context anchors, not copied.

Scoring (dependency-free, good enough for a few thousand short lines):
  - token Jaccard + char-trigram overlap on the SITUATION (their message),
  - a bonus when the intent tag matches (greeting/question/invite/ack/…),
  - a bonus for the same contact,
  - a small bonus for shared content words with the reply-worthy part.
"""

import re
from dataclasses import dataclass

_WORD_RE = re.compile(r"[а-яёa-z0-9]+", re.IGNORECASE)
_STOP = {"и", "в", "не", "на", "я", "что", "то", "а", "с", "по", "как", "это", "но", "ну", "да", "ты", "у", "же"}

_TAG_RES = (
    ("greeting", re.compile(r"(?iu)^(ну\s+)?(прив|здаров|здарова|ку\b|хай|йо\b|доброе|добрый|hello|hi\b|чё как|че как|как дела|как ты|как жизнь)")),
    ("invite", re.compile(r"(?iu)\b(го\b|погнали|давай в|давай на|катку|дуо\b|в дот|выйдешь|выйдем|встрет|погуля|подъедешь|заедешь|будем\??|когда сможешь|ты всё\??)")),
    ("question", re.compile(r"(?iu)[?？]|\b(почему|зачем|как|что|чё|че|кто|где|когда|скольк|можешь|сможешь|будешь|дома|свободен|во сколько)\b")),
    ("ack", re.compile(r"(?iu)^(ок|окей|угу|ага|\+|пон|понял|ясн|спс|спасибо|лан|ладно|хорошо)[.!)\s]*$")),
    ("laugh", re.compile(r"(?iu)^([ахx]{3,}|л+о+л+|к+е+к+|п+х+а+\w*|аз+аз+\w*)[).!\s]*$")),
    ("hostile", re.compile(r"(?iu)\b(нахуй|пош[её]л ты|долбо|чмо|мразь|ботяр|конч|дебил)\b")),
)


def intent_tag(text: str) -> str:
    t = (text or "").strip()
    if not t:
        return "empty"
    for tag, rx in _TAG_RES:
        if rx.search(t):
            return tag
    return "statement"


def _tokens(text: str) -> set[str]:
    return {w.lower() for w in _WORD_RE.findall(text or "")}


def _content_tokens(text: str) -> set[str]:
    return {w for w in _tokens(text) if w not in _STOP and len(w) > 2}


def _trigrams(text: str) -> set[str]:
    s = re.sub(r"\s+", " ", (text or "").lower()).strip()
    return {s[i : i + 3] for i in range(max(0, len(s) - 2))}


def similarity(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    jac = len(ta & tb) / len(ta | tb) if (ta or tb) else 0.0
    ga, gb = _trigrams(a), _trigrams(b)
    tri = len(ga & gb) / len(ga | gb) if (ga or gb) else 0.0
    return round(0.6 * jac + 0.4 * tri, 4)


@dataclass
class StyleExample:
    context: str          # the contact's message(s) that prompted the reply
    reply: str            # Owner's real reply
    contact_key: str = ""
    tone: str = ""
    score: float = 0.0
    tag: str = ""


class ExampleRetriever:
    def __init__(self, examples: list[StyleExample] | None = None):
        self.examples: list[StyleExample] = []
        for e in (examples or []):
            e.tag = e.tag or intent_tag(e.context or e.reply)
            self.examples.append(e)

    def add(self, context: str, reply: str, contact_key: str = "", tone: str = "") -> None:
        if not (reply or "").strip():
            return
        self.examples.append(
            StyleExample(context=context, reply=reply, contact_key=contact_key, tone=tone,
                         tag=intent_tag(context or reply))
        )

    def search(
        self,
        query: str,
        *,
        contact_key: str = "",
        k: int = 4,
        prefer_same_contact: bool = True,
        floor: float = 0.04,
    ) -> list[StyleExample]:
        q_tag = intent_tag(query)
        q_content = _content_tokens(query)
        scored: list[StyleExample] = []
        for ex in self.examples:
            base = similarity(query, ex.context or ex.reply)
            s = base
            if q_tag != "statement" and ex.tag == q_tag:
                s += 0.12
            if q_content and _content_tokens(ex.context) & q_content:
                s += 0.06
            if prefer_same_contact and contact_key and ex.contact_key == contact_key:
                s += 0.10
            scored.append(StyleExample(ex.context, ex.reply, ex.contact_key, ex.tone, round(s, 4), ex.tag))
        scored.sort(key=lambda e: e.score, reverse=True)
        # de-dupe near-identical replies
        out: list[StyleExample] = []
        seen: set[str] = set()
        for e in scored:
            if e.score < floor:
                break
            key = re.sub(r"\s+", " ", e.reply.lower()).strip()[:40]
            if key in seen:
                continue
            seen.add(key)
            out.append(e)
            if len(out) >= k:
                break
        return out

    def style_block(self, query: str, *, contact_key: str = "", k: int = 4) -> str:
        hits = self.search(query, contact_key=contact_key, k=k)
        if not hits:
            return ""
        lines = ["Похожие реальные ответы владелец (только манера + подход, не копируй дословно):"]
        for h in hits:
            ctx = re.sub(r"\s+", " ", h.context or "").strip()[:60]
            rep = re.sub(r"\s+", " ", h.reply).strip()[:80]
            lines.append(f"- на «{ctx}» → {rep}" if ctx else f"- {rep}")
        return "\n".join(lines)
