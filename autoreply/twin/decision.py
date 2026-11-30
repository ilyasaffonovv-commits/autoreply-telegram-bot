from __future__ import annotations

"""DECISION ENGINE: not just WHAT Owner replies, but WHETHER he replies at all.

Outcomes: REPLY | WAIT | IGNORE | OWNER_REQUIRED

Inputs considered:
 - message character (question / greeting / ack / hostile / low-content)
 - relationship (reply_rate from ContactProfile)
 - whether the conversation looks finished
 - whether Owner already wrote last / a takeover window is active
 - several incoming messages in a row (burst -> wait for them to finish)
 - section-11 sensitive topics -> OWNER_REQUIRED
"""

import re
import time
from dataclasses import dataclass

from .facts import requires_owner

_QUESTION_RE = re.compile(r"(?iu)[?？]|\b(почему|зачем|как|что|кто|где|когда|сколько|можно|будешь|придёшь|скинь)\b")
_CLOSER_RE = re.compile(r"(?iu)^(ок|окей|спс|спасибо|лан|ладно|пон|понял|всё|все|давай|до\s+связи|поздрав|споки|пока)\b[.!)\s]*$")
_ACK_RE = re.compile(r"(?iu)^(ок|окей|угу|ага|\+|понял|ясно|хорошо|спс)\b[.!)\s]*$")
_GREET_RE = re.compile(r"(?iu)^(прив|здаров|ку\b|хай|йо|доброе|добрый|hello|hi)\b")


@dataclass
class Decision:
    action: str            # REPLY | WAIT | IGNORE | OWNER_REQUIRED
    reason: str = ""
    confidence: float = 0.5


def decide(
    incoming_text: str,
    *,
    reply_rate: float = 0.9,
    conversation_idle_sec: float = 0.0,
    owner_wrote_last: bool = False,
    takeover_active: bool = False,
    incoming_burst_pending: bool = False,
    is_hostile: bool = False,
    has_open_question: bool = False,
    conversation_finished: bool = False,
    now: float | None = None,
) -> Decision:
    t = (incoming_text or "").strip()
    now = now if now is not None else time.time()

    if takeover_active:
        return Decision("WAIT", "takeover window active", 0.95)
    if requires_owner(t):
        return Decision("OWNER_REQUIRED", "sensitive topic (section 11)", 0.9)
    if not t:
        return Decision("IGNORE", "no text content", 0.8)
    if incoming_burst_pending:
        return Decision("WAIT", "contact still typing more messages", 0.8)

    if is_hostile:
        # Owner does answer trolls, but sharply — still a REPLY, just flagged
        return Decision("REPLY", "hostile, short comeback", 0.7)

    has_question = bool(_QUESTION_RE.search(t)) or has_open_question

    if _ACK_RE.match(t) and owner_wrote_last and not has_question:
        return Decision("IGNORE", "bare acknowledgement after my message", 0.75)
    if _CLOSER_RE.match(t) and owner_wrote_last:
        return Decision("IGNORE", "conversation closed", 0.7)

    if has_question:
        return Decision("REPLY", "direct / open question", 0.85)
    if _GREET_RE.match(t):
        return Decision("REPLY", "greeting", 0.8)

    if conversation_finished and not has_question:
        return Decision("IGNORE", "conversation looks finished", 0.6)

    if owner_wrote_last and not has_question:
        # low pressure to answer; sometimes Owner just leaves it
        if reply_rate < 0.5:
            return Decision("IGNORE", "low reply-rate contact, no question", 0.6)
        return Decision("WAIT", "no question, I wrote last", 0.55)

    if len(t) <= 3:
        return Decision("REPLY", "short nudge, keep it going", 0.6)

    if conversation_idle_sec > 3 * 86400:
        return Decision("REPLY", "long gap, light re-open", 0.55)

    return Decision("REPLY", "default: message expects a reply", 0.6)
