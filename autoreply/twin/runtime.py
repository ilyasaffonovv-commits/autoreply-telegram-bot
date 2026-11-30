from __future__ import annotations

"""TwinRuntime — the Digital Twin as the live AI pipeline inside BotEngine.

One pipeline, modes differ only in the final gate:

    telegram event -> identity -> conversation state -> context builder
      -> decision (REPLY/WAIT/IGNORE/OWNER_REQUIRED)
      -> content (what Owner means)  ── Level A
      -> style   (his real manner)   ── Level B  (reuses sanitize/polish/critic)
      -> ReplyPlan
      -> gate:  OFF=nothing · SHADOW=store prediction · DRAFT/SMART=store draft
                AUTO=send via Telegram Business (only if live_send + gate pass)

Owner takeover cancels any in-flight generation and resolves the open shadow
prediction against Owner's real reply.
"""

import json
import re
import threading
import time
from dataclasses import dataclass
from typing import Any

from ..business import sanitize_reply, DEFAULT_OWNER_FACTS
from ..critic import polish_draft, critic_issues
from .contact_profile import ContactProfile
from .context_builder import build_context, BuiltContext
from .conversation_state import ConversationState
from .decision import decide
from .facts import reply_makes_forbidden_claim, requires_owner
from .global_profile import GlobalProfile
from .message_shape import plan_messages, ReplyPlan
from .modes import normalize_mode, resolve_action
from .retrieval import ExampleRetriever

_STALE_PREDICTION_SEC = 45 * 60      # after this with no owner reply => Owner ignored it
_BURST_MERGE_SEC = 90               # a new incoming within this of an open prediction => same burst
_GEN_TIMEOUT_SEC = 60


@dataclass
class TwinResult:
    action: str = "WAIT"            # REPLY | WAIT | IGNORE | OWNER_REQUIRED
    reason: str = ""
    intent: str = ""
    plan: ReplyPlan | None = None
    mode: str = "OFF"
    outcome: str = "none"          # none | shadow | draft | send
    shadow_id: int | None = None
    sent: bool = False


def _content_prompt(gp: GlobalProfile, bctx: BuiltContext, profile: ContactProfile | None) -> str:
    parts = [
        "Ты — владелец. Реши ПО СМЫСЛУ, что бы ты ответил этому человеку в этой ситуации.",
        "Верни ОДНУ короткую фразу — суть ответа, обычными словами, БЕЗ имитации стиля, "
        "без мата ради мата. Не выдумывай факты, деньги, встречи, обещания, точное время. "
        "Если по-честному тебе тут сказать нечего или нужен факт которого нет — верни: PASS",
    ]
    cb = bctx.prompt_block()
    if cb:
        parts.append(cb)
    return "\n\n".join(parts)


def _style_prompt(gp: GlobalProfile, bctx: BuiltContext, profile: ContactProfile | None) -> str:
    parts = [
        "Ты — владелец, пишешь в личку своими руками. Не ассистент, не бот, ничего не объясняешь.",
        gp.prompt_block(),
    ]
    if profile:
        parts.append("С ЭТИМ КОНТАКТОМ:\n" + profile.prompt_block())
    if bctx.retrieved:
        lines = ["как ты раньше отвечал в похожих ситуациях (манера, не копия):"]
        for e in bctx.retrieved:
            rep = re.sub(r"\s+", " ", e.reply).strip()[:90]
            lines.append(f"- {rep}")
        parts.append("\n".join(lines))
    if bctx.state:
        sb = bctx.state.prompt_block()
        if sb:
            parts.append(sb)
    parts.append(
        "Напиши ответ так, как реально написал бы ты: та же длина, регистр, сокращения, "
        "без точек в конце, мат только где он у тебя естественен. Чаще 1 сообщение, "
        "иногда 2, редко 3 — не простыня. Несколько мыслей — перенос строки. "
        "Только сам ответ, без пояснений."
    )
    return "\n\n".join(p for p in parts if p and p.strip())


def _one_call_prompt(gp: GlobalProfile, bctx: BuiltContext, profile: ContactProfile | None) -> str:
    parts = [
        "Ты — владелец, отвечаешь человеку в личке своими руками. Не ассистент, не бот.",
        "СНАЧАЛА про себя пойми, что ты хочешь сказать по смыслу в этой ситуации. "
        "ПОТОМ напиши это своей реальной манерой. Верни ТОЛЬКО финальный ответ.",
        gp.prompt_block(),
    ]
    if profile:
        parts.append("С ЭТИМ КОНТАКТОМ:\n" + profile.prompt_block())
    cb = bctx.prompt_block()
    if cb:
        parts.append(cb)
    parts.append(
        "Так же коротко и в той же манере (регистр, сокращения, без точек в конце, "
        "мат только где естественно). Чаще всего 1 сообщение, иногда 2, редко 3 — "
        "не пиши простыню из 4-5 строк. Несколько мыслей — перенос строки. "
        "Не выдумывай факты, деньги, встречи, обещания, точное время."
    )
    return "\n\n".join(p for p in parts if p and p.strip())


def _chat_messages(bctx: BuiltContext, incoming: str) -> list[dict[str, str]]:
    out = [{"role": m["role"], "content": m["content"][:400]} for m in bctx.chat_messages(12)]
    if not out or out[-1].get("content") != incoming:
        out.append({"role": "user", "content": incoming[:400]})
    return out


def _clean_model_text(raw: str) -> str:
    raw = re.sub(r"<\|[^|]*\|>", " ", raw or "")
    raw = re.sub(r"(?im)^\s*(assistant|system|user|owner|autoreply)\s*[:\-]\s*", "", raw)
    return raw


class TwinRuntime:
    def __init__(
        self,
        twin: Any,
        llm: Any,
        *,
        global_profile: GlobalProfile | None = None,
        retriever: ExampleRetriever | None = None,
        owner_facts: str = "",
        predict_modes: tuple[str, ...] = ("SHADOW", "DRAFT", "SMART", "AUTO"),
        async_predict: bool = True,
        two_pass: bool = False,
        live_send: bool = False,
        telegram: Any = None,
        logger: Any = None,
    ):
        self.twin = twin
        self.llm = llm
        self.global_profile = global_profile or GlobalProfile()
        self.retriever = retriever or ExampleRetriever()
        self.owner_facts = owner_facts or DEFAULT_OWNER_FACTS
        self.predict_modes = predict_modes
        self.async_predict = async_predict
        self.two_pass = two_pass
        self.live_send = live_send            # HARD default off; real send only when True
        self.telegram = telegram
        self._log = logger
        self._cancel: dict[int, threading.Event] = {}
        self._gen_token: dict[int, object] = {}
        self._lock = threading.Lock()

    # ---- helpers -------------------------------------------------
    def _debug(self, kind: str, msg: str) -> None:
        try:
            if self._log:
                self._log("info", kind, msg)
        except Exception:
            pass

    @staticmethod
    def contact_key(sender: dict[str, Any], title: str = "") -> tuple[str, int | None]:
        sender = sender or {}
        tg_id = int(sender.get("id") or 0) or None
        name = (sender.get("first_name") or title or sender.get("username") or "").strip().lower()
        name = re.sub(r"\s+", " ", name)
        return (name or (f"id:{tg_id}" if tg_id else "unknown")), tg_id

    def mode(self, key: str, tg_id: int | None) -> str:
        return normalize_mode(self.twin.get_mode(key, tg_id))

    def _load_state(self, chat_id: int, contact_key: str) -> ConversationState:
        st = ConversationState.from_json(self.twin.get_conv_state(chat_id))
        st.chat_id = chat_id
        st.contact_key = contact_key or st.contact_key
        return st

    def _save_state(self, st: ConversationState) -> None:
        try:
            self.twin.save_conv_state(st.chat_id, st.contact_key, st.to_json())
        except Exception as exc:  # noqa: BLE001
            self._debug("twin", f"save_state failed: {exc}")

    def _cancel_event(self, chat_id: int) -> threading.Event:
        with self._lock:
            ev = self._cancel.get(chat_id)
            if ev is None or ev.is_set():
                ev = threading.Event()
                self._cancel[chat_id] = ev
            return ev

    def cancel(self, chat_id: int) -> None:
        with self._lock:
            ev = self._cancel.get(chat_id)
            self._gen_token[chat_id] = object()  # invalidate any in-flight generation
        if ev:
            ev.set()

    def _new_gen_token(self, chat_id: int) -> object:
        tok = object()
        with self._lock:
            self._gen_token[chat_id] = tok
        return tok

    def _token_current(self, chat_id: int, tok: object) -> bool:
        with self._lock:
            return self._gen_token.get(chat_id) is tok

    def _sweep_stale(self) -> None:
        try:
            for row in self.twin.open_predictions_older_than(_STALE_PREDICTION_SEC):
                self.twin.resolve_prediction(int(row["id"]), "", real_msgs=[], real_action="IGNORE")
        except Exception:
            pass

    def sweep(self) -> None:
        """Periodic maintenance the engine can call from its poll loop."""
        self._sweep_stale()

    # ---- generation --------------------------------------------
    def _stylize(self, meaning: str, bctx: BuiltContext, profile: ContactProfile | None) -> tuple[str, list[str]]:
        system = _style_prompt(self.global_profile, bctx, profile)
        msgs = [{"role": "user", "content": f"смысл ответа: {meaning}\nнапиши это как ты"}]
        result = self.llm.generate(msgs, system)
        return self._finish(result.text, bctx, profile)

    def _finish(self, raw_text: str, bctx: BuiltContext, profile: ContactProfile | None) -> tuple[str, list[str]]:
        # Owner bursts ~2-3 msgs when he bursts at all; keep the twin from
        # over-producing 5-6 line walls the context sometimes nudges out.
        text = sanitize_reply(_clean_model_text(raw_text), max_chars=320, max_lines=4)
        register = (profile.tone if profile else "") or "street"
        gender = "female" if register in {"soft", "close"} else "unknown"
        recent = bctx.my_recent[-3:] if bctx.my_recent else None
        text = polish_draft(text, register=register, gender=gender, recent=recent, name="")
        # validator: drop lines the critic flags as AI-ish / off-language
        issues = critic_issues(text, gender=gender, register=register, recent=recent, incoming=bctx.incoming)
        if {"ai", "english"} & set(issues):
            kept = [
                ln for ln in text.splitlines()
                if ln.strip()
                and not ({"ai", "english"} & set(critic_issues(ln, gender=gender, register=register)))
            ]
            text = "\n".join(kept).strip()
        if reply_makes_forbidden_claim(text):
            text = "хз, попозже скажу"
        plan = plan_messages(text)
        if plan.action != "REPLY" or not plan.messages:
            return "", []
        return "\n".join(plan.messages), plan.messages

    def generate(
        self,
        incoming: str,
        bctx: BuiltContext,
        profile: ContactProfile | None,
        *,
        cancel: threading.Event | None = None,
    ) -> tuple[str, str, list[str]]:
        """Return (intent, text, messages). intent == '' when single-pass."""
        if cancel and cancel.is_set():
            return "", "", []
        if self.two_pass:
            sysc = _content_prompt(self.global_profile, bctx, profile)
            r1 = self.llm.generate(_chat_messages(bctx, incoming), sysc)
            intent = sanitize_reply(_clean_model_text(r1.text), max_chars=200, max_lines=2)
            if intent.strip().upper().startswith("PASS") or len(intent.strip()) < 2:
                return intent, "", []
            if cancel and cancel.is_set():
                return intent, "", []
            text, msgs = self._stylize(intent, bctx, profile)
            return intent, text, msgs
        # single call
        system = _one_call_prompt(self.global_profile, bctx, profile)
        r = self.llm.generate(_chat_messages(bctx, incoming), system)
        text, msgs = self._finish(r.text, bctx, profile)
        return "", text, msgs

    def predict_reply(
        self,
        incoming: str,
        history: list[dict[str, Any]],
        contact_profile: ContactProfile | None,
        key: str,
        *,
        state: ConversationState | None = None,
        reply_target: str = "",
    ) -> tuple[str, list[str]]:
        """Compat + offline entry point: build context, generate, return (text, msgs)."""
        bctx = build_context(
            incoming, history, state=state, retriever=self.retriever,
            contact_key=key, owner_facts=self.owner_facts, reply_target=reply_target,
        )
        _intent, text, msgs = self.generate(incoming, bctx, contact_profile)
        return text, msgs

    # ---- engine hooks -----------------------------------------
    def observe_incoming(
        self,
        chat_id: int,
        sender: dict[str, Any],
        incoming: str,
        history: list[dict[str, Any]],
        *,
        title: str = "",
        owner_wrote_last: bool = False,
        takeover_active: bool = False,
        is_hostile: bool = False,
        reply_target: str = "",
        ts: float | None = None,
    ) -> TwinResult | None:
        incoming = (incoming or "").strip()
        sender = sender or {}
        ts = ts if (ts and ts > 1e9) else time.time()
        if not incoming:
            return None
        key, tg_id = self.contact_key(sender, title)
        m = self.mode(key, tg_id)
        if m == "OFF":
            return None

        self._sweep_stale()

        state = self._load_state(chat_id, key)
        state.update_incoming(incoming, ts)
        if takeover_active:
            state.note_takeover(ts + 15 * 60)
        self._save_state(state)

        # burst merge: an open prediction from seconds ago = same burst, redo it
        open_row = self.twin.open_prediction(key)
        merge_id = None
        if open_row and (time.time() - float(open_row.get("created_at") or 0)) < _BURST_MERGE_SEC:
            merge_id = int(open_row["id"])
        elif open_row:
            # older open prediction, contact wrote again without me answering => I ignored it
            try:
                self.twin.resolve_prediction(int(open_row["id"]), "", real_msgs=[], real_action="IGNORE")
            except Exception:
                pass

        profile = self.twin.get_profile(key, tg_id)
        d = decide(
            incoming,
            reply_rate=(profile.reply_rate if profile else 0.9),
            conversation_idle_sec=state.idle_sec(ts),
            owner_wrote_last=(owner_wrote_last or state.who_wrote_last == "owner"),
            takeover_active=takeover_active or state.takeover_until > ts,
            is_hostile=is_hostile,
            has_open_question=bool(state.open_questions),
            conversation_finished=state.looks_finished(ts),
        )
        if requires_owner(incoming):
            d = type(d)("OWNER_REQUIRED", "sensitive topic (section 11)", 0.9)

        res = TwinResult(action=d.action, reason=d.reason, mode=m)

        bctx = build_context(
            incoming, history, state=state, retriever=self.retriever,
            contact_key=key, owner_facts=self.owner_facts, reply_target=reply_target,
        )
        cancel_ev = self._cancel_event(chat_id)
        gen_tok = self._new_gen_token(chat_id)

        def _run() -> None:
            intent, text, msgs = "", "", []
            if d.action == "REPLY" and m in self.predict_modes:
                try:
                    intent, text, msgs = self.generate(incoming, bctx, profile, cancel=cancel_ev)
                except Exception as exc:  # noqa: BLE001
                    self._debug("twin", f"generate failed chat={chat_id}: {exc}")
                    if self._token_current(chat_id, gen_tok) and not cancel_ev.is_set():
                        self.twin.record_prediction(
                            incoming, f"[{d.action}] provider error", contact_key=key,
                            prediction_msgs=[], pred_action=d.action, intent="provider_error",
                        )
                    return
            if cancel_ev.is_set() or not self._token_current(chat_id, gen_tok):
                self._debug("twin", f"gen superseded/cancelled chat={chat_id}")
                return
            plan = plan_messages("\n".join(msgs)) if msgs else ReplyPlan(action=d.action, reason=d.reason)
            res.plan = plan
            res.intent = intent
            pred_text = "\n".join(msgs) if msgs else f"[{d.action}] {d.reason}"
            if merge_id is not None:
                try:
                    with self.twin._lock:
                        self.twin.conn.execute(
                            "UPDATE twin_shadow SET incoming=?, prediction=?, prediction_msgs=?, pred_action=?, intent=? WHERE id=?",
                            (incoming, pred_text, json.dumps(msgs, ensure_ascii=False),
                             d.action, intent, merge_id),
                        )
                    res.shadow_id = merge_id
                except Exception:
                    pass
            if res.shadow_id is None:
                res.shadow_id = self.twin.record_prediction(
                    incoming, pred_text, contact_key=key,
                    prediction_msgs=msgs, pred_action=d.action, intent=intent,
                )
            outcome = resolve_action(m, global_pause=self.twin.global_pause(), decision=d.action)
            res.outcome = outcome
            if outcome == "draft" and msgs:
                self.twin.add_twin_draft(chat_id, key, incoming, plan.render(), m)
            elif outcome == "send" and msgs:
                self._maybe_send(chat_id, sender, plan, cancel_ev, res)
            self._debug(
                "twin",
                f"chat={chat_id} mode={m} action={d.action} outcome={outcome} "
                f"intent={intent[:40]!r} text={pred_text[:60]!r}",
            )

        needs_gen = d.action == "REPLY" and m in self.predict_modes
        if self.async_predict and needs_gen:
            threading.Thread(target=_run, daemon=True, name=f"twin-{chat_id}").start()
            res.outcome = "pending"
            return res
        _run()
        return res

    def _conn_id_for(self, chat_id: int) -> str | None:
        """Business connection id for this chat, if the runtime was given a resolver."""
        fn = getattr(self, "conn_resolver", None)
        if callable(fn):
            try:
                return fn(chat_id)
            except Exception:
                return None
        return None

    def _maybe_send(self, chat_id: int, sender: dict, plan: ReplyPlan, cancel_ev: threading.Event, res: TwinResult) -> None:
        if not self.live_send or self.telegram is None:
            self._debug("twin", f"AUTO send suppressed chat={chat_id} (live_send={self.live_send})")
            return
        if self.twin.global_pause() or cancel_ev.is_set():
            return
        conn_id = self._conn_id_for(chat_id)
        try:
            for i, part in enumerate(plan.messages):
                if cancel_ev.is_set():
                    return
                if i and plan.delay_pattern and i < len(plan.delay_pattern):
                    time.sleep(min(4.0, plan.delay_pattern[i]))
                self.telegram.send_message(chat_id, part, business_connection_id=conn_id)
            res.sent = True
            self._debug("twin", f"AUTO sent chat={chat_id} parts={len(plan.messages)}")
        except Exception as exc:  # noqa: BLE001
            self._debug("twin", f"AUTO send failed chat={chat_id}: {exc}")

    def observe_owner_reply(
        self, chat_id: int, sender: dict[str, Any], owner_text: str, *, title: str = "", ts: float | None = None
    ) -> dict[str, Any] | None:
        key, tg_id = self.contact_key(sender, title)
        ts = ts if (ts and ts > 1e9) else time.time()
        self.cancel(chat_id)  # kill any in-flight generation / send

        state = self._load_state(chat_id, key)
        state.update_owner(owner_text, ts)
        self._save_state(state)

        row = self.twin.open_prediction(key)
        if not row:
            return None
        owner_text = (owner_text or "").strip()
        try:
            scores = self.twin.resolve_prediction(
                int(row["id"]),
                owner_text,
                real_msgs=[owner_text] if owner_text else [],
                real_action="REPLY" if owner_text else "IGNORE",
            )
        except Exception as exc:  # noqa: BLE001
            self._debug("twin", f"resolve failed chat={chat_id}: {exc}")
            return None
        self._debug("twin", f"resolved chat={chat_id} sim={scores.get('OWNER_SIMILARITY_SCORE')}")
        return scores
