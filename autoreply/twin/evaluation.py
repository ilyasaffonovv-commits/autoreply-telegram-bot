from __future__ import annotations

"""EVALUATION: local quality scoring of the Digital Twin.

Every metric is in [0, 1] and computed ONLY from real shadow/test samples
(a prediction paired with the real Owner reply). No made-up "97% accuracy" —
if there are no samples, the aggregate returns None.

    STYLE_MATCH          - shared vocabulary + register cues
    LENGTH_MATCH         - closeness of message length
    VOCABULARY_MATCH     - Jaccard over content words
    MESSAGE_COUNT_MATCH  - same number of messages in the burst
    TONE_MATCH           - profanity / emoji / casing agreement
    DECISION_MATCH       - predicted REPLY/WAIT/IGNORE == what Owner did

    OWNER_SIMILARITY_SCORE = weighted mean of the above per sample
"""

import re
from statistics import mean

_WORD_RE = re.compile(r"[а-яёa-z0-9]+", re.IGNORECASE)
_PROF_RE = re.compile(r"(?iu)\b(бля\w*|сук[аиуе]|нах\w*|пизд\w*|ху[йяе]\w*|ебан\w*)\b")
_EMOJI_RE = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF]")
_STOP = {"и", "а", "но", "в", "на", "с", "ну", "да", "не", "то", "же", "бы", "ты", "я"}


def _words(t: str) -> list[str]:
    return [w.lower() for w in _WORD_RE.findall(t or "")]


def _content_words(t: str) -> set[str]:
    return {w for w in _words(t) if w not in _STOP and len(w) > 2}


def length_match(pred: str, real: str) -> float:
    lp, lr = len(pred or ""), len(real or "")
    if lp == 0 and lr == 0:
        return 1.0
    return round(1.0 - abs(lp - lr) / max(lp, lr, 1), 4)


def vocabulary_match(pred: str, real: str) -> float:
    a, b = _content_words(pred), _content_words(real)
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return round(len(a & b) / len(a | b), 4)


def message_count_match(pred_msgs: list[str], real_msgs: list[str]) -> float:
    cp = max(1, len([m for m in pred_msgs if (m or "").strip()]))
    cr = max(1, len([m for m in real_msgs if (m or "").strip()]))
    return round(1.0 - abs(cp - cr) / max(cp, cr), 4)


def tone_match(pred: str, real: str) -> float:
    def feats(t: str) -> tuple[bool, bool, bool]:
        return (
            bool(_PROF_RE.search(t or "")),
            bool(_EMOJI_RE.search(t or "")),
            bool(t) and t.strip()[:1].islower(),
        )

    fp, fr = feats(pred), feats(real)
    return round(sum(1 for x, y in zip(fp, fr) if x == y) / 3, 4)


def style_match(pred: str, real: str) -> float:
    return round(0.5 * vocabulary_match(pred, real) + 0.5 * tone_match(pred, real), 4)


def decision_match(pred_action: str, real_action: str) -> float:
    return 1.0 if (pred_action or "").upper() == (real_action or "").upper() else 0.0


_WEIGHTS = {
    "style": 0.25,
    "length": 0.15,
    "vocab": 0.20,
    "count": 0.15,
    "tone": 0.15,
    "decision": 0.10,
}


def owner_similarity_score(
    pred: str,
    real: str,
    *,
    pred_msgs: list[str] | None = None,
    real_msgs: list[str] | None = None,
    pred_action: str = "REPLY",
    real_action: str = "REPLY",
) -> dict[str, float]:
    pred_msgs = pred_msgs if pred_msgs is not None else [m for m in (pred or "").split("\n") if m.strip()]
    real_msgs = real_msgs if real_msgs is not None else [m for m in (real or "").split("\n") if m.strip()]
    parts = {
        "style": style_match(pred, real),
        "length": length_match(pred, real),
        "vocab": vocabulary_match(pred, real),
        "count": message_count_match(pred_msgs, real_msgs),
        "tone": tone_match(pred, real),
        "decision": decision_match(pred_action, real_action),
    }
    total = round(sum(_WEIGHTS[k] * v for k, v in parts.items()), 4)
    return {**parts, "OWNER_SIMILARITY_SCORE": total}


def aggregate_similarity(samples: list[dict]) -> dict | None:
    """samples: list of dicts as returned by owner_similarity_score. -> means."""
    rows = [s for s in samples if isinstance(s, dict) and "OWNER_SIMILARITY_SCORE" in s]
    if not rows:
        return None
    keys = ["style", "length", "vocab", "count", "tone", "decision", "OWNER_SIMILARITY_SCORE"]
    out = {k: round(mean(r[k] for r in rows if k in r), 4) for k in keys if any(k in r for r in rows)}
    out["n"] = len(rows)
    return out
