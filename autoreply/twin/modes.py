from __future__ import annotations

"""Per-contact modes and the global kill switch.

Modes (per contact, DEFAULT = OFF):

    OFF     - do nothing at all
    SHADOW  - observe, generate a prediction, store it, never send. Wait for the
              real Owner reply and compare (main training stage).
    DRAFT   - generate and show the owner a suggested reply, never auto-send
    AUTO    - allowed to send automatically AFTER the safety gate passes
    SMART   - the system itself picks REPLY / WAIT / OWNER_REQUIRED, and only a
              clean REPLY is auto-sent

GLOBAL PAUSE has absolute priority: when it is on, no automatic message ever
leaves the account regardless of per-contact mode. SHADOW/DRAFT still work
(they never send), so learning continues during a global pause.
"""

from typing import Literal

Mode = Literal["OFF", "SHADOW", "DRAFT", "AUTO", "SMART"]

MODES: tuple[Mode, ...] = ("OFF", "SHADOW", "DRAFT", "AUTO", "SMART")
DEFAULT_MODE: Mode = "OFF"

# What the twin is allowed to DO with a generated reply for a given mode.
#   "none"   - discard, only logging
#   "shadow" - store as prediction for later comparison, never surface
#   "draft"  - surface to the owner as a suggestion
#   "send"   - eligible for auto-send (still subject to safety gate + decision)
Outcome = Literal["none", "shadow", "draft", "send"]


def normalize_mode(value: str | None) -> Mode:
    v = (value or "").strip().upper()
    if v in MODES:
        return v  # type: ignore[return-value]
    return DEFAULT_MODE


def resolve_action(
    mode: str | None,
    *,
    global_pause: bool,
    decision: str = "REPLY",
) -> Outcome:
    """Collapse (mode, global_pause, decision) into a single allowed outcome."""
    m = normalize_mode(mode)
    if m == "OFF":
        return "none"
    if m == "SHADOW":
        return "shadow"
    if m == "DRAFT":
        return "draft"
    # AUTO / SMART
    if decision != "REPLY":
        # SMART said wait/ignore/owner -> never a silent send
        return "draft" if decision == "OWNER_REQUIRED" else "none"
    if global_pause:
        # kill switch: downgrade an auto-send to a draft the owner can send
        return "draft"
    return "send"


def can_send(mode: str | None, *, global_pause: bool, decision: str = "REPLY") -> bool:
    return resolve_action(mode, global_pause=global_pause, decision=decision) == "send"
