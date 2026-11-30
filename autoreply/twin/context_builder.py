from __future__ import annotations

"""CONTEXT BUILDER — assemble the relevant slice of the world before generation.

Not a fixed tiny window. Picks:
  - the current burst + a window of recent turns (bigger when the talk is sparse)
  - the message being replied to / quoted
  - my last few replies to this contact
  - relevant historical (situation -> my reply) examples from retrieval
  - conversation state (open questions, plans, who wrote last)
  - known + inferred facts
Everything is length-capped; selection is by relevance, not volume.
"""

import re
from dataclasses import dataclass, field
from typing import Any

from .conversation_state import ConversationState
from .facts import FactBook
from .retrieval import ExampleRetriever, StyleExample

_MEDIA_TAG_RE = re.compile(r"\[(фото|видео|кружок|гиф|стикер|голосов\w*|аудио|картинк\w*|файл[^\]]*|геолокация|место[^\]]*)\]", re.I)


@dataclass
class BuiltContext:
    incoming: str = ""
    recent: list[dict[str, str]] = field(default_factory=list)   # [{role, content}]
    reply_target: str = ""
    my_recent: list[str] = field(default_factory=list)
    retrieved: list[StyleExample] = field(default_factory=list)
    state: ConversationState | None = None
    facts: FactBook | None = None
    media_tags: list[str] = field(default_factory=list)

    def chat_messages(self, limit: int = 12) -> list[dict[str, str]]:
        return self.recent[-limit:]

    def prompt_block(self) -> str:
        parts: list[str] = []
        if self.reply_target:
            parts.append(f"ОН ОТВЕЧАЕТ НА ТВОЮ ФРАЗУ: «{self.reply_target[:160]}»")
        if self.state:
            sb = self.state.prompt_block()
            if sb:
                parts.append(sb)
        if self.media_tags:
            parts.append("во входящем есть: " + ", ".join(sorted(set(self.media_tags))) + " — учитывай это, но не выдумывай что на них")
        if self.my_recent:
            parts.append("твои последние ответы этому человеку:\n" + "\n".join(f"- {m[:120]}" for m in self.my_recent[-3:]))
        if self.retrieved:
            lines = ["как ты раньше отвечал в похожих ситуациях (манера + подход, не копия):"]
            for e in self.retrieved:
                ctx = re.sub(r"\s+", " ", e.context or "").strip()[:70]
                rep = re.sub(r"\s+", " ", e.reply).strip()[:90]
                lines.append(f"- «{ctx}» → {rep}" if ctx else f"- {rep}")
            parts.append("\n".join(lines))
        if self.facts:
            fb = self.facts.prompt_block(max_chars=900)
            if fb:
                parts.append(fb)
        return "\n\n".join(p for p in parts if p and p.strip())


def _window_size(state: ConversationState | None, history_len: int) -> int:
    """Bigger window when the conversation is sparse / topic-heavy."""
    if state is None:
        return 8
    idle = state.idle_sec()
    base = 8
    if idle > 3600:            # long gap: pull more history to re-anchor
        base = 12
    if state.pending_plans or state.known_agreements:
        base = max(base, 12)
    if state.open_questions:
        base = max(base, 10)
    return min(base, max(4, history_len))


def _infer_facts(history: list[dict[str, Any]], owner_facts: str) -> FactBook:
    blob = " ".join(str(h.get("content") or "") for h in history if h.get("role") == "user")
    inferred: list[str] = []
    for sent in re.split(r"(?<=[.!?\n])\s+", blob):
        s = sent.strip()
        if 8 < len(s) < 120 and re.search(r"(?iu)\b(я|меня|мой|мне|у меня|мы)\b", s):
            inferred.append(s)
    return FactBook(known=owner_facts, inferred=inferred[-6:])


def build_context(
    incoming: str,
    history: list[dict[str, Any]],
    *,
    state: ConversationState | None = None,
    retriever: ExampleRetriever | None = None,
    contact_key: str = "",
    owner_facts: str = "",
    reply_target: str = "",
    k_examples: int = 4,
) -> BuiltContext:
    incoming = (incoming or "").strip()
    hist = [h for h in history if h.get("role") in {"user", "assistant"}]
    win = _window_size(state, len(hist))
    recent = [
        {"role": h["role"], "content": re.sub(r"\s+", " ", str(h.get("content") or "")).strip()[:300]}
        for h in hist[-win:]
        if str(h.get("content") or "").strip()
    ]
    my_recent = [h["content"] for h in recent if h["role"] == "assistant"]

    retrieved: list[StyleExample] = []
    if retriever is not None:
        query = incoming
        if state and state.current_topic:
            query = f"{incoming} {state.current_topic}"
        retrieved = retriever.search(query, contact_key=contact_key, k=k_examples)

    media_tags = [m.group(1).lower() for m in _MEDIA_TAG_RE.finditer(incoming)]

    return BuiltContext(
        incoming=incoming,
        recent=recent,
        reply_target=reply_target or "",
        my_recent=my_recent,
        retrieved=retrieved,
        state=state,
        facts=_infer_facts(hist, owner_facts),
        media_tags=media_tags,
    )
