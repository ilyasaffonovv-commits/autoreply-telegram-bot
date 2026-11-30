"""Digital Twin foundation for the Owner personal auto-reply project.

This package is ADDITIVE. It does not modify the working Bot API engine.
It provides the architectural layers described in the project concept:

    contact profile -> conversation memory -> personality -> decision
    -> model -> style rewriter/validator -> safety gate -> send/wait/ignore

Nothing here sends real Telegram messages. Wiring into the live engine is a
later, explicitly gated milestone (see STATE.md).
"""

from .modes import Mode, DEFAULT_MODE, resolve_action, MODES
from .contact_profile import ContactProfile
from .facts import FactBook, FactStatus, requires_owner, classify_fact
from .message_shape import ReplyPlan, plan_messages
from .decision import Decision, decide
from .retrieval import ExampleRetriever, StyleExample, intent_tag
from .store import TwinStore
from .conversation_state import ConversationState
from .context_builder import build_context, BuiltContext
from .evaluation import (
    owner_similarity_score,
    length_match,
    vocabulary_match,
    message_count_match,
    style_match,
    tone_match,
    decision_match,
    aggregate_similarity,
)

__all__ = [
    "Mode",
    "MODES",
    "DEFAULT_MODE",
    "resolve_action",
    "ContactProfile",
    "FactBook",
    "FactStatus",
    "requires_owner",
    "classify_fact",
    "ReplyPlan",
    "plan_messages",
    "Decision",
    "decide",
    "ExampleRetriever",
    "StyleExample",
    "intent_tag",
    "TwinStore",
    "ConversationState",
    "build_context",
    "BuiltContext",
    "owner_similarity_score",
    "length_match",
    "vocabulary_match",
    "message_count_match",
    "style_match",
    "tone_match",
    "decision_match",
    "aggregate_similarity",
]
