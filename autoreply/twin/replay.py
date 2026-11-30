from __future__ import annotations

"""HISTORICAL REPLAY — honest offline evaluation on real history.

For each sample: take the context BEFORE Owner's real reply, let the twin
predict, then compare with the real reply. The real reply is never used to
build the prediction, and the sample's own (context->reply) pair is removed
from the retrieval corpus to avoid leakage.
"""

import random
import re
from typing import Any

from .contact_profile import ContactProfile
from .conversation_state import ConversationState
from .decision import decide
from .evaluation import owner_similarity_score, aggregate_similarity
from .global_profile import GlobalProfile
from .retrieval import ExampleRetriever
from .runtime import TwinRuntime


def pick_samples(samples: list[dict[str, Any]], n: int = 25, seed: int = 7) -> list[dict[str, Any]]:
    ok = [
        s for s in samples
        if s.get("context") and s.get("reply")
        and 3 <= len(" ".join(s["context"][-1:])) <= 240
        and 2 <= s.get("char_len", 0) <= 240
    ]
    rng = random.Random(seed)
    rng.shuffle(ok)
    picked: list[dict[str, Any]] = []
    seen_contacts: dict[str, int] = {}
    for s in ok:
        c = s.get("contact_key") or ""
        if seen_contacts.get(c, 0) >= 3:
            continue
        seen_contacts[c] = seen_contacts.get(c, 0) + 1
        picked.append(s)
        if len(picked) >= n:
            break
    return picked


_GENERIC = {
    "хз", "хз пока", "ну хз", "не знаю", "норм", "ну норм", "ок", "лан", "ага",
    "че", "чё", "а че", "хз че", "не понял", "мб", "хз мб", "ну да", "да", "хз попозже скажу",
    "хз, попозже скажу", "не в теме",
}


def _is_generic(text: str) -> bool:
    t = re.sub(r"\s+", " ", (text or "").lower()).strip(" .!?)(")
    lines = [x.strip(" .!?)(") for x in t.split("\n") if x.strip()]
    return bool(lines) and all(ln in _GENERIC for ln in lines)


def _retriever_without(samples: list[dict[str, Any]], drop_idx: int) -> ExampleRetriever:
    r = ExampleRetriever()
    for i, s in enumerate(samples):
        if i == drop_idx:
            continue
        r.add(" / ".join((s.get("context") or [])[-2:]), "\n".join(s.get("reply") or []), contact_key=s.get("contact_key") or "")
    return r


def run_replay(
    samples: list[dict[str, Any]],
    llm: Any,
    global_profile: GlobalProfile,
    twin_store: Any,
    *,
    contact_profiles: dict[str, ContactProfile] | None = None,
    owner_facts: str = "",
    n: int = 25,
    persist: bool = True,
    two_pass: bool = False,
) -> dict[str, Any]:
    contact_profiles = contact_profiles or {}
    all_indexed = list(enumerate(samples))
    chosen = pick_samples(samples, n=n)
    chosen_ids = {id(s) for s in chosen}
    rows: list[dict[str, Any]] = []
    scored: list[dict[str, float]] = []

    for real_idx, s in all_indexed:
        if id(s) not in chosen_ids:
            continue
        retr = _retriever_without(samples, real_idx)
        rt = TwinRuntime(
            twin_store, llm,
            global_profile=global_profile,
            retriever=retr,
            owner_facts=owner_facts,
            async_predict=False,
            two_pass=two_pass,
        )
        key = s.get("contact_key") or ""
        prof = contact_profiles.get(key)
        ctx_lines = s.get("context") or [""]
        history = [{"role": "user", "content": c} for c in ctx_lines[:-1]]
        incoming = ctx_lines[-1]
        # rebuild a light conversation state from the visible context
        st = ConversationState(chat_id=real_idx, contact_key=key)
        for c in ctx_lines:
            st.update_incoming(c)
        # decision the twin would make (real turns are all REPLY, so decision
        # match here is informative only when the twin says WAIT/IGNORE)
        d = decide(
            incoming,
            reply_rate=(prof.reply_rate if prof else 0.9),
            has_open_question=bool(st.open_questions),
            conversation_finished=st.looks_finished(),
        )
        try:
            prediction, pred_msgs = rt.predict_reply(incoming, history, prof, key, state=st)
        except Exception as exc:  # noqa: BLE001
            rows.append({"incoming": incoming, "twin": f"<error: {exc}>", "real": "\n".join(s["reply"]), "score": 0.0})
            continue
        real = "\n".join(s.get("reply") or [])
        sc = owner_similarity_score(
            prediction, real,
            pred_msgs=pred_msgs or None, real_msgs=s.get("reply") or None,
            pred_action=d.action, real_action="REPLY",
        )
        scored.append(sc)
        rows.append({
            "contact": s.get("contact_title") or key,
            "incoming": incoming,
            "twin": prediction,
            "real": real,
            "decision": d.action,
            "generic": _is_generic(prediction),
            "score": sc["OWNER_SIMILARITY_SCORE"],
            "parts": {k: sc[k] for k in ("style", "length", "vocab", "count", "tone", "decision")},
        })
        if persist:
            try:
                sid = twin_store.record_prediction(
                    incoming, prediction or "[REPLY]", contact_key=f"replay:{key}",
                    prediction_msgs=pred_msgs, pred_action="REPLY",
                )
                twin_store.resolve_prediction(sid, real, real_msgs=s.get("reply") or [], real_action="REPLY")
            except Exception:
                pass

    agg = aggregate_similarity(scored)
    rows.sort(key=lambda r: r["score"], reverse=True)
    generic = sum(1 for r in rows if r.get("generic"))
    non_reply = sum(1 for r in rows if r.get("decision") not in (None, "REPLY"))
    return {
        "n": len(scored),
        "aggregate": agg,
        "generic_replies": generic,
        "generic_share": round(generic / len(rows), 3) if rows else 0.0,
        "non_reply_decisions": non_reply,
        "two_pass": two_pass,
        "rows": rows,
    }
