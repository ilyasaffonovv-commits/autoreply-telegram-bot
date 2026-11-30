from __future__ import annotations

"""MESSAGE SHAPE: one AI response != one Telegram message.

A generated draft may naturally be several short messages ("да" / "щас буду" /
"минут 20"). This turns a draft into a ReplyPlan the Telegram layer can send as
a burst, with a per-gap delay pattern that imitates typing/thinking pauses.
"""

import re
from dataclasses import dataclass, field

from ..splitter import burst_chat

Action = str  # REPLY | WAIT | IGNORE | OWNER_REQUIRED


@dataclass
class ReplyPlan:
    action: Action = "REPLY"
    messages: list[str] = field(default_factory=list)
    delay_pattern: list[float] = field(default_factory=list)  # seconds before each message
    reason: str = ""

    def render(self) -> str:
        if self.action != "REPLY":
            return f"ACTION: {self.action}" + (f"  ({self.reason})" if self.reason else "")
        lines = ["ACTION: REPLY", "", "MESSAGES:"]
        lines += [f"{i + 1}. {m}" for i, m in enumerate(self.messages)]
        lines += ["", "DELAY_PATTERN:", ", ".join(f"{d:.1f}s" for d in self.delay_pattern)]
        return "\n".join(lines)


def _typing_delay(text: str, *, first: bool) -> float:
    # ~0.9s base + reading/typing time, capped; first message a touch slower
    base = 1.2 if first else 0.5
    return round(min(6.0, base + len(text) / 45.0), 1)


def plan_messages(
    draft: str,
    *,
    action: Action = "REPLY",
    fortune: bool = False,
    reason: str = "",
) -> ReplyPlan:
    if action != "REPLY":
        return ReplyPlan(action=action, reason=reason)
    parts = [p for p in burst_chat(draft or "", fortune=fortune) if p.strip()]
    if not parts:
        return ReplyPlan(action="WAIT", reason="empty draft")
    delays = [_typing_delay(p, first=(i == 0)) for i, p in enumerate(parts)]
    return ReplyPlan(action="REPLY", messages=parts, delay_pattern=delays, reason=reason)


def observed_shape(owner_turn_texts: list[str]) -> int:
    """How many messages Owner really sent for one turn (for shadow comparison)."""
    return max(1, len([t for t in owner_turn_texts if (t or "").strip()]))
