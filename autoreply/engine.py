from __future__ import annotations

import base64
import random
import threading
import time
import traceback
from collections import defaultdict
from typing import Any, Callable

from .business import (
    PERSONA_LOCK,
    turn_logic,
    REWRITE_GENDER,
    REWRITE_NO_LEAK,
    business_decision,
    connection_can_reply,
    contact_persona_suffix,
    clock_hint,
    guess_contact_gender,
    infer_spoken_gender,
    guess_register,
    DEFAULT_OWNER_FACTS,
    finalize_style,
    has_male_address,
    is_ai_echo,
    is_ack_only,
    is_hype_only,
    is_bad_reply,
    is_laugh_only,
    laugh_reply,
    sticker_answer,
    photo_reaction,
    is_leak_reply,
    is_low_content,
    is_owner_outgoing,
    needs_owner,
    wants_silence,
    is_bot_probe,
    is_sincere_bot_question,
    is_hostile,
    is_joke_thread,
    strip_killjoy,
    strip_pushback,
    casual_lowercase,
    strip_filler_bubbles,
    strip_echo,
    drop_survey,
    strip_invented,
    dry_punch,
    bot_denial,
    is_ping,
    ping_reply,
    is_lone_question,
    lone_q_reply,
    is_stale_message,
    sanitize_reply,
    strip_male_address,
    style_for_register,
)
from .commands import CommandRouter
from .config import Config
from .fewshot import FewShot
from .llm import LLM, LLMUnavailable
from .critic import critic_issues, polish_draft, rating_block, repeated_opener, REWRITE_CRITIC
from .memory import extract_facts, is_junk_line, topic_hint
from .media import extract_audio_wav, extract_video_jpegs, reencode_jpeg, which_ffmpeg
from .dotcmds import LONG_RUNNING, canonical, is_known, parse_dot, render_bio, run_dot
from .msglog import MAX_CARD_ITEMS, MAX_TEXT, delete_card, edit_card, message_media, person_name, shown
from .photos import needs_photo, search_stock_photo
from .policy import (
    chat_kind,
    extract_text,
    extract_visual,
    extract_voice,
    extract_place,
    is_forwarded,
    is_service_message,
    parse_command,
    quoted_snippet,
    should_autoreply,
)
from .secrets import redact
from .splitter import burst_chat
from .storage import Store
from .tarot import is_fortune_intent
from .telegram_api import TelegramAPI, TelegramError
from .tools import TOOL_RULES, gather_tools, meme_hint


SERVICE_NOTICE = (
    "Это служебный бот автоответчика аккаунта. Пишите в обычную личку человеку, не сюда."
)


class BotEngine:
    def __init__(self, cfg: Config, store: Store, telegram: TelegramAPI, llm: LLM, twin: Any = None):
        self.cfg = cfg
        self.store = store
        self.telegram = telegram
        self.llm = llm
        self.twin = twin  # optional autoreply.twin.runtime.TwinRuntime (shadow pipeline)
        self.fewshot = FewShot(cfg.root / "data")  # живые реплики владелец для промпта; без файла блок пустой
        self.bot_id = 0
        self.bot_username = cfg.bot_username
        self.running = False
        self.last_poll_at = 0.0
        self.last_error = ""
        self.last_latency_ms = 0
        self.started_at = time.time()
        self._last_409 = 0.0
        self._polls = 0
        self.can_connect_to_business = False
        self._admin_cache: dict[int, tuple[float, list[int]]] = {}
        self._admin_lock = threading.Lock()
        self._jobs: dict[int, dict[str, Any]] = {}
        self._jobs_lock = threading.Lock()
        self._burst: dict[int, dict[str, Any]] = {}
        self._chat_locks: dict[int, threading.Lock] = defaultdict(threading.Lock)
        self._skip_notify: dict[int, float] = {}
        self._dot_lock = threading.Lock()
        self._dot_busy: set[int] = set()  # chats where an animation / "typing…" is running
        self._dot_stop: set[int] = set()  # chats where the owner typed ".стоп" for the running job
        self._rotor_stop: threading.Event | None = None  # set = the bio rotation stops
        self._rng = random.Random()
        self.commands = CommandRouter(
            cfg,
            store,
            telegram,
            llm,
            get_bot_id=lambda: self.bot_id,
            get_bot_username=lambda: self.bot_username,
            admin_lookup=self.admin_ids,
            cancel_chat=self._cancel_pending,
            cancel_all=self._cancel_all_pending,
            twin_store=getattr(twin, "twin", None),
            twin_runtime=twin,
        )
        stored_p = store.get_setting("llm_primary")
        if stored_p in {"local", "grok", "auto"}:
            primary = "local" if stored_p == "auto" else stored_p
            self.cfg.llm_primary = primary
            self.llm.llm_primary = primary

    def identify(self, me: dict[str, Any] | None = None) -> dict[str, Any]:
        me = me or self.telegram.get_me()
        self.bot_id = int(me.get("id") or 0)
        self.bot_username = str(me.get("username") or self.cfg.bot_username).lstrip("@")
        self.can_connect_to_business = bool(me.get("can_connect_to_business"))
        self.store.set_setting("bot_id", str(self.bot_id))
        self.store.set_setting("bot_username", self.bot_username)
        if (self.store.get_setting("owner_facts_ver") or "") != "5":
            self.store.set_setting("owner_facts", DEFAULT_OWNER_FACTS)
            self.store.set_setting("owner_facts_ver", "5")
        self.store.set_bool("can_connect_to_business", self.can_connect_to_business)
        try:
            self.fewshot.warm()
        except Exception as exc:  # без примеров бот работает как раньше
            self.store.log_event("warn", "fewshot", str(exc))
        if self.cfg.owner_id:
            existing = self.store.get_owner_id()
            if not existing:
                self.store.set_owner_id(int(self.cfg.owner_id))
        first_name = str(me.get("first_name") or "")
        padded = f" {first_name.lower()} "
        if "assistant" in padded or " ai " in padded:
            try:
                self.telegram.set_my_name("Owner")
            except Exception as exc:
                self.store.log_event("warn", "name", str(exc))
        self._select_model()
        from .style import STYLE_CARD_VER, refresh_style_card

        if (
            not (self.store.get_setting("style_card") or "").strip()
            or (self.store.get_setting("style_card_ver") or "") != STYLE_CARD_VER
        ):
            try:
                refresh_style_card(self.store, self.commands.owner_id())
            except Exception as exc:
                self.store.log_event("warn", "style", str(exc))
        return me

    def _select_model(self) -> None:
        health = {}
        try:
            health = self.llm.health()
        except Exception as exc:
            self.store.log_event("warn", "llm", f"health: {exc}")
            return
        available = list(health.get("models") or [])
        stored = self.store.get_setting("ollama_model")
        chosen = None
        if stored:
            lowered = {name.lower(): name for name in available}
            if stored.lower() in lowered:
                chosen = lowered[stored.lower()]
            else:
                for name in available:
                    if stored.lower() in name.lower() or name.lower().startswith(stored.lower()):
                        chosen = name
                        break
        if not chosen:
            chosen = self.llm.pick_model(available)
        if chosen:
            self.cfg.ollama_model = chosen
            self.llm.ollama_model = chosen
            self.store.set_setting("ollama_model", chosen)

    def admin_ids(self, chat_id: int) -> list[int]:
        now = time.time()
        with self._admin_lock:
            cached = self._admin_cache.get(chat_id)
            if cached and now - cached[0] < 60:
                return list(cached[1])
        ids: list[int] = []
        try:
            members = self.telegram.get_chat_administrators(chat_id)
            for member in members:
                user = member.get("user") or {}
                uid = user.get("id")
                if uid:
                    ids.append(int(uid))
        except Exception as exc:
            self.store.log_event("warn", "admins", str(exc))
        with self._admin_lock:
            self._admin_cache[chat_id] = (now, ids)
        return ids

    def dry_run(self) -> bool:
        return self.store.get_bool("dry_run", self.cfg.dry_run)

    def global_auto(self) -> bool:
        return self.store.get_bool("global_auto", True)

    def set_dry_run(self, value: bool) -> None:
        self.store.set_bool("dry_run", value)
        self.cfg.dry_run = value

    def set_global_auto(self, value: bool) -> None:
        self.store.set_bool("global_auto", value)

    def resume_chat(self, chat_id: int) -> None:
        self.store.set_auto_mode(chat_id, "auto")
        self.store.set_pause_until(chat_id, 0)
        self.store.log_event("info", "resume", f"chat={chat_id}")

    def pause_chat(self, chat_id: int) -> None:
        self.store.set_auto_mode(chat_id, "paused")
        self.store.log_event("info", "pause", f"chat={chat_id}")

    def notify_owner(self, text: str) -> None:
        owner = self.commands.owner_id()
        if not owner:
            return
        try:
            self.telegram.send_message(owner, redact(text))
        except Exception as exc:
            self.store.log_event("warn", "notify", str(exc))

    def handle_update(self, update: dict[str, Any]) -> dict[str, Any]:
        update_id = int(update.get("update_id") or 0)
        result: dict[str, Any] = {"update_id": update_id, "action": "skip"}
        if update_id and self.store.seen_update(update_id):
            result["action"] = "duplicate"
            return result
        try:
            if update.get("business_connection"):
                return self._handle_connection(update["business_connection"], result)
            if update.get("deleted_business_messages"):
                return self._handle_deleted_business(update["deleted_business_messages"], result)
            if update.get("edited_business_message"):
                return self._handle_edited_business(update["edited_business_message"], result)
            if update.get("business_message"):
                return self._handle_business(update["business_message"], result)
            message = update.get("message")
            if not message:
                result["action"] = "ignored_non_message"
                return result
            return self._handle_direct(message, result)
        except Exception as exc:
            self.last_error = redact(str(exc))
            self.store.log_event("error", "handler", redact(f"{exc}\n{traceback.format_exc()[-1500:]}"))
            result["action"] = "error"
            result["error"] = redact(str(exc))
            return result

    def _refuse_foreign_connection(self, conn_id: Any, user_id: Any) -> None:
        """Somebody else linked this bot in *their* Telegram Business settings: log it, tell the owner once."""
        self.store.log_event("warn", "connection", f"foreign connection refused id={str(conn_id)[:8]} user={user_id}")
        key = f"foreign_conn:{conn_id}"
        if not self.store.get_setting(key):
            self.store.set_setting(key, "1")
            self.notify_owner(
                f"⚠️ Аккаунт {user_id} подключил этого бота к своему Telegram Business. "
                "Это не ты, я его игнорирую: ничего не читаю и не отвечаю."
            )

    def _verified_connection(self, conn_id: str) -> dict[str, Any] | None:
        """The stored connection, only if it is the owner's own account. A connection id the bot has not seen yet
        (e.g. the database was recreated) is asked from Telegram once; anyone else's account is refused."""
        owner = self.commands.owner_id()
        conn = self.store.get_connection(conn_id)
        if conn is None:
            try:
                fetched = self.telegram.get_business_connection(conn_id)
            except Exception as exc:  # noqa: BLE001
                self.store.log_event("warn", "connection", f"cannot verify connection {conn_id[:8]}: {type(exc).__name__}")
                return None
            who = int((fetched.get("user") or {}).get("id") or 0)
            if owner and who != owner:
                self._refuse_foreign_connection(conn_id, who)
                return None
            self.store.upsert_connection(fetched)
            conn = self.store.get_connection(conn_id)
        if conn is not None and owner and int(conn.get("user_id") or 0) != owner:
            self._refuse_foreign_connection(conn_id, conn.get("user_id"))
            return None
        return conn

    def _handle_connection(self, conn: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
        user = conn.get("user") or {}
        cid = conn.get("id")
        owner = self.commands.owner_id()
        if owner and int(user.get("id") or 0) != owner:
            self._refuse_foreign_connection(cid, user.get("id"))
            result["action"] = "connection_foreign"
            return result
        self.store.upsert_connection(conn)
        enabled = bool(conn.get("is_enabled", True))
        result["action"] = "connection_on" if enabled else "connection_off"
        result["business_connection_id"] = cid
        self.store.log_event(
            "info",
            "connection",
            f"{'on' if enabled else 'off'} id={cid} user={user.get('id')} can_reply={connection_can_reply(conn)}",
        )
        name = user.get("first_name") or user.get("username") or "аккаунт"
        if enabled:
            self.notify_owner(
                f"Telegram Business подключён ({name}). "
                f"can_reply={'да' if connection_can_reply(conn) else 'нет'}. "
                f"Сейчас {'DRY RUN' if self.dry_run() else 'LIVE'}."
            )
        else:
            self.notify_owner(f"Telegram Business отключён ({name}). Автоответы остановлены.")
        return result

    def msg_log_enabled(self) -> bool:
        return self.store.get_bool("msg_log", True)

    def _is_contact_message(self, message: dict[str, Any]) -> bool:
        """A message from the other person (not the owner, not this bot answering for the owner)."""
        uid = int((message.get("from") or {}).get("id") or 0)
        return bool(uid) and uid != self.commands.owner_id() and not is_ai_echo(message, self.bot_id)

    def _remember_incoming(self, message: dict[str, Any]) -> None:
        """Keep the contact's message for a while so an edit or deletion can be shown to the owner later."""
        if not self.msg_log_enabled() or not self._is_contact_message(message):
            return
        try:
            chat = message.get("chat") or {}
            user = message.get("from") or {}
            mid = int(message.get("message_id") or 0)
            if not mid:
                return
            kind, file_id = message_media(message)
            self.store.cache_biz_message(
                int(chat.get("id") or 0),
                mid,
                from_id=int(user.get("id") or 0),
                name=person_name(user, chat),
                username=user.get("username") or chat.get("username"),
                kind=kind,
                file_id=file_id,
                text=extract_text(message)[:MAX_TEXT],
            )
        except Exception as exc:  # noqa: BLE001 - never log message text
            self.store.log_event("warn", "msglog", f"cache failed: {type(exc).__name__}")

    def _report_edit(self, message: dict[str, Any]) -> None:
        if not self.msg_log_enabled() or not self._is_contact_message(message):
            return
        try:
            chat = message.get("chat") or {}
            user = message.get("from") or {}
            chat_id = int(chat.get("id") or 0)
            mid = int(message.get("message_id") or 0)
            old = self.store.get_biz_message(chat_id, mid) if mid else None
            kind, _file_id = message_media(message)
            new_text = extract_text(message)[:MAX_TEXT]
            self._remember_incoming(message)
            if old and old.get("text") == new_text and old.get("kind") == kind:
                return  # nothing the owner could read changed (entities, link preview, …)
            self.notify_owner(
                edit_card(
                    person_name(user, chat),
                    user.get("username") or chat.get("username"),
                    int(user.get("id") or 0),
                    shown(old.get("text") or "", old.get("kind") or "text") if old else None,
                    shown(new_text, kind),
                )
            )
        except Exception as exc:  # noqa: BLE001
            self.store.log_event("warn", "msglog", f"edit card failed: {type(exc).__name__}")

    def _report_deleted(self, chat_id: int, ids: set[int]) -> None:
        if not self.msg_log_enabled() or not chat_id or not ids:
            return
        try:
            rows = self.store.take_biz_messages(chat_id, sorted(ids))
            if not rows:
                return
            first = rows[0]
            self.notify_owner(
                delete_card(
                    first.get("name") or str(chat_id),
                    first.get("username"),
                    int(first.get("from_id") or 0),
                    [shown(r.get("text") or "", r.get("kind") or "text") for r in rows],
                )
            )
            owner = self.commands.owner_id()
            for r in [r for r in rows if r.get("file_id") and r.get("kind") != "text"][:MAX_CARD_ITEMS]:
                try:
                    self.telegram.send_media_by_id(owner, r["kind"], r["file_id"])
                except Exception as exc:  # noqa: BLE001
                    self.store.log_event("warn", "msglog", f"resend {r.get('kind')} failed: {type(exc).__name__}")
        except Exception as exc:  # noqa: BLE001
            self.store.log_event("warn", "msglog", f"delete card failed: {type(exc).__name__}")

    def _handle_deleted_business(self, payload: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
        chat = payload.get("chat") or {}
        chat_id = int(chat.get("id") or 0)
        ids = {int(x) for x in (payload.get("message_ids") or []) if x}
        conn_id = str(payload.get("business_connection_id") or "")
        if conn_id:
            if self._verified_connection(conn_id) is None:
                result["action"] = "unknown_connection"
                return result
            self._report_deleted(chat_id, ids)
        burst = self._burst.get(chat_id) or {}
        mid = int((burst.get("message") or {}).get("message_id") or 0)
        pending = chat_id in self._jobs
        if chat_id and ids and (mid in ids or pending):
            self._cancel_pending(chat_id)
            self._burst.pop(chat_id, None)
            result["action"] = "cancelled_deleted"
            self.store.log_event("info", "business", f"deleted cancel chat={chat_id}")
            return result
        result["action"] = "deleted_business"
        return result

    def _handle_edited_business(self, message: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
        chat = message.get("chat") or {}
        chat_id = int(chat.get("id") or 0)
        conn_id = str(message.get("business_connection_id") or "")
        if conn_id:
            if self._verified_connection(conn_id) is None:
                result["action"] = "unknown_connection"
                return result
            self._report_edit(message)
        pending = chat_id in self._jobs or chat_id in self._burst
        if not pending:
            result["action"] = "skip_edited"
            return result
        self._cancel_pending(chat_id)
        return self._handle_business(message, result)

    def _handle_direct(self, message: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
        chat = message.get("chat") or {}
        user = message.get("from") or {}
        chat_id = int(chat.get("id") or 0)
        user_id = int(user.get("id") or 0)
        kind = chat_kind(chat)
        title = chat.get("title") or chat.get("username") or user.get("first_name")
        row = self.store.ensure_chat(chat_id, kind if kind != "group" else str(chat.get("type")), title, self.cfg.default_group_mode)
        if user_id:
            self.store.upsert_user(user_id, user.get("username"), user.get("first_name"))

        text = extract_text(message)
        parsed = parse_command(text, self.bot_username)
        owner = self.commands.owner_id()
        if parsed and kind == "private" and owner and user_id != owner:
            if not float(row.get("last_bot_ts") or 0):
                self.telegram.send_message(chat_id, SERVICE_NOTICE)
                self.store.touch_bot_reply(chat_id)
            result["action"] = "stranger_command"
            return result
        if parsed:
            cmd, args = parsed
            reply = self.commands.handle(cmd, args, message, chat, kind)
            if reply is None:
                result["action"] = "unknown_command"
                return result
            self.telegram.send_message(chat_id, reply, reply_to=message.get("message_id"))
            result["action"] = f"command:{cmd}"
            self.store.log_event("info", "command", f"/{cmd} chat={chat_id} user={user_id}")
            return result

        if kind == "private":
            owner = self.commands.owner_id()
            if owner and user_id == owner:
                # his own private chat with the bot: answer from the private facts file (never to contacts, no LLM)
                reply = self.commands.facts_reply(text) if chat_id == user_id else None
                if reply:
                    self.telegram.send_message(chat_id, reply, reply_to=message.get("message_id"))
                    result["action"] = "owner_facts"
                    self.store.log_event("info", "owner_facts", f"chat={chat_id}")
                    return result
                result["action"] = "owner_dm"
                return result
            if not float(row.get("last_bot_ts") or 0):
                self.telegram.send_message(chat_id, SERVICE_NOTICE)
                self.store.touch_bot_reply(chat_id)
            result["action"] = "service_notice"
            return result

        mode = row.get("mode") or self.cfg.default_group_mode
        now = time.time()
        if not should_autoreply(
            kind,
            mode,
            message,
            bot_username=self.bot_username,
            bot_id=self.bot_id,
            bot_names=self.cfg.bot_names,
            last_bot_ts=float(row.get("last_bot_ts") or 0),
            now=now,
        ):
            result["action"] = "no_trigger"
            result["mode"] = mode
            return result

        if not text.strip():
            result["action"] = "empty"
            return result

        return self._generate_and_send(
            chat_id=chat_id,
            user_id=user_id,
            text=text,
            row=row,
            message=message,
            result=result,
            business_connection_id=None,
            as_persona=False,
        )

    DOT_LIMIT = 15  # dot-commands per minute, a loop/typo guard
    DOT_STEP_SEC = 0.9  # pause between animation frames (Telegram throttles faster edits)
    DOT_TYPING_PULSE = 4.0  # a chat action lasts ~5 s, so repeat it
    DOT_SLICE_SEC = 0.25  # how often a sleeping job looks for ".стоп"
    ROTATE_SEC = 900.0  # ".ротация": pause between two bio changes
    ROTATE_MAX_CHANGES = 48  # ...and it stops by itself after this many (12 h at 15 min)
    DOT_GPT_SYSTEM = "Отвечай по-русски, коротко (1-3 предложения), по делу, без вступлений и без упоминания, кто ты."

    def dot_enabled(self) -> bool:
        return self.store.get_bool("dot_cmds", True)

    def _try_dot_command(self, message: dict[str, Any], conn_id: str, chat_id: int, result: dict[str, Any]) -> bool:
        """The owner typed ".coin" & co. in one of their chats: answer in their name, remove the command.
        Only the owner's own outgoing messages count (never the contact's, never this bot's echo)."""
        owner = self.commands.owner_id()
        if not (self.dot_enabled() and owner and is_owner_outgoing(message, owner)) or is_ai_echo(message, self.bot_id):
            return False
        parsed = parse_dot(extract_text(message))
        if not parsed or not is_known(parsed[0]):
            return False
        name, args = canonical(parsed[0]), parsed[1]
        now = time.time()
        self._dot_times = [t for t in getattr(self, "_dot_times", []) if now - t < 60]
        if len(self._dot_times) >= self.DOT_LIMIT:
            result["action"] = "dot_rate_limited"
            return True
        self._dot_times.append(now)
        if name == "hack" and not args.strip():
            # ".хакер" with no target "hacks" the person in this chat: only their first name from the chat card is used
            args = " ".join(str((message.get("chat") or {}).get("first_name") or "").split())[:30]
        out = run_dot(name, args)
        result["action"] = f"dot:{name}"
        result["chat_id"] = chat_id
        mid = int(message.get("message_id") or 0)
        long_job = name in LONG_RUNNING and bool(out.animation or out.typing or out.repeat)
        if long_job:
            with self._dot_lock:
                busy = chat_id in self._dot_busy
                self._dot_busy.add(chat_id)
            if busy:
                self.notify_owner("В этом чате уже идёт анимация или «печатает», подожди, пока закончится.")
                result["action"] = "dot_busy"
                return True
            self._dot_delete_command(conn_id, mid)  # the chat should show only the result, so remove the command first
        if out.stop:
            with self._dot_lock:
                running = chat_id in self._dot_busy
                if running:
                    self._dot_stop.add(chat_id)
            if not running:
                self.notify_owner("В этом чате сейчас ничего не идёт.")
        if out.chat_text:
            self._dot_send(chat_id, conn_id, out.chat_text)
        if out.dice:
            self._dot_dice(chat_id, conn_id, out.dice)
        if out.owner_note:
            self.notify_owner(out.owner_note)
        if out.profile:
            self._dot_profile(conn_id, *out.profile)
        if out.rotate:
            self._dot_rotate_start(conn_id, out.rotate)
        if out.rotate_stop:
            self._dot_rotate_stop()
        if out.llm_prompt:
            threading.Thread(
                target=self._dot_gpt, args=(chat_id, conn_id, out.llm_prompt), daemon=True, name="autoreply-dot-gpt"
            ).start()
        if long_job:
            threading.Thread(
                target=self._dot_long, args=(chat_id, conn_id, out), daemon=True, name="autoreply-dot-long"
            ).start()
        else:
            self._dot_delete_command(conn_id, mid)
        self.store.log_event("info", "dot", f".{name} chat={chat_id}")  # never the arguments
        return True

    def _dot_delete_command(self, conn_id: str, mid: int) -> None:
        if not mid:
            return
        try:
            self.telegram.delete_business_messages(conn_id, [mid])
        except Exception as exc:  # noqa: BLE001 - e.g. the delete right is off: the command just stays visible
            self.store.log_event("warn", "dot", f"cannot delete command: {type(exc).__name__}")

    def _dot_long(self, chat_id: int, conn_id: str, out: Any) -> None:
        """Animations (one message edited frame by frame) and the "typing…" indicator, in the background."""
        try:
            if out.animation:
                frames = list(out.animation)
                sent = self.telegram.send_message(chat_id, frames[0], business_connection_id=conn_id)
                message_id = int((sent or [{}])[0].get("message_id") or 0)
                for i, frame in enumerate(frames[1:]):
                    factor = out.delays[i] if out.delays and i < len(out.delays) else out.step_factor
                    if not message_id or self._dot_sleep(chat_id, self.DOT_STEP_SEC * factor):
                        break
                    self.telegram.edit_business_text(chat_id, message_id, frame, conn_id)
            elif out.repeat:
                text, times = out.repeat
                for i in range(times):
                    if i and self._dot_sleep(chat_id, self.DOT_STEP_SEC * 1.2):
                        break
                    self.telegram.send_message(chat_id, text, business_connection_id=conn_id)
            elif out.typing:
                action, seconds = out.typing
                end = time.time() + seconds
                while time.time() < end:
                    self.telegram.send_chat_action(chat_id, action, business_connection_id=conn_id)
                    if self._dot_sleep(chat_id, max(0.0, min(self.DOT_TYPING_PULSE, end - time.time()))):
                        break
        except Exception as exc:  # noqa: BLE001
            self.store.log_event("warn", "dot", f"long job stopped: {type(exc).__name__}")
            self.notify_owner("Анимация остановилась: Telegram не дал отправить или поправить сообщение.")
        finally:
            with self._dot_lock:
                self._dot_busy.discard(chat_id)
                self._dot_stop.discard(chat_id)

    def _dot_sleep(self, chat_id: int, seconds: float) -> bool:
        """Sleep, but wake up for ".стоп". True = the owner stopped this chat's job."""
        end = time.time() + seconds
        while True:
            with self._dot_lock:
                if chat_id in self._dot_stop:
                    return True
            left = end - time.time()
            if left <= 0:
                return False
            time.sleep(min(self.DOT_SLICE_SEC, left))

    def _dot_dice(self, chat_id: int, conn_id: str, emoji: str) -> None:
        try:
            self.telegram.send_dice(chat_id, emoji, business_connection_id=conn_id)
        except Exception as exc:  # noqa: BLE001
            self.store.log_event("warn", "dot", f"dice failed: {type(exc).__name__}")
            self.notify_owner("Не получилось отправить кубик: проверь право «Отвечать на сообщения» у бота.")

    def _dot_rotate_start(self, conn_id: str, items: list[str]) -> None:
        with self._dot_lock:
            if self._rotor_stop is not None:
                self._rotor_stop.set()  # a new list replaces the old rotation
            stop = self._rotor_stop = threading.Event()
        threading.Thread(
            target=self._dot_rotate_loop, args=(conn_id, list(items), stop), daemon=True, name="autoreply-dot-rotate"
        ).start()
        self.notify_owner(
            f"Био будет меняться по кругу (раз в {max(1, int(self.ROTATE_SEC // 60))} мин, не больше "
            f"{self.ROTATE_MAX_CHANGES} смен). Остановить: .ротация стоп. Последний текст останется в био; "
            "вернуть своё: .bio текст или .bio clear."
        )

    def _dot_rotate_stop(self) -> None:
        with self._dot_lock:
            stop, self._rotor_stop = self._rotor_stop, None
        if stop is None:
            self.notify_owner("Смена био сейчас не идёт.")
            return
        stop.set()
        self.notify_owner("Смена био остановлена. В био остался последний текст: .bio текст или .bio clear.")

    def _dot_rotate_loop(self, conn_id: str, items: list[str], stop: threading.Event) -> None:
        for i in range(self.ROTATE_MAX_CHANGES):
            if stop.is_set():
                return
            text = render_bio(items[i % len(items)], time.strftime("%H:%M"))[:140]
            try:
                self.telegram.set_business_bio(conn_id, text)
            except Exception as exc:  # noqa: BLE001
                self.store.log_event("warn", "dot", f"rotate stopped: {type(exc).__name__}")
                self.notify_owner("Смена био остановилась: Telegram не дал поменять био, проверь права бота на профиль.")
                return
            if stop.wait(self.ROTATE_SEC):
                return
        with self._dot_lock:
            if self._rotor_stop is stop:
                self._rotor_stop = None
        self.notify_owner(f"Смена био закончилась ({self.ROTATE_MAX_CHANGES} смен). Текущее био осталось, как есть.")

    def _dot_send(self, chat_id: int, conn_id: str, text: str) -> None:
        try:
            self.telegram.send_message(chat_id, text, business_connection_id=conn_id)
        except Exception as exc:  # noqa: BLE001
            self.store.log_event("warn", "dot", f"send failed: {type(exc).__name__}")
            self.notify_owner("Не смог отправить ответ на команду с точкой: проверь право «Отвечать на сообщения» у бота.")

    def _dot_profile(self, conn_id: str, field: str, value: str) -> None:
        try:
            if field == "bio":
                self.telegram.set_business_bio(conn_id, value)
                self.notify_owner("Био обновлено." if value else "Био очищено.")
            else:
                first, _, last = value.partition(" ")
                self.telegram.set_business_name(conn_id, first, last.strip())
                self.notify_owner(f"Имя профиля теперь: {value}")
        except Exception as exc:  # noqa: BLE001
            self.store.log_event("warn", "dot", f"profile {field} failed: {type(exc).__name__}")
            self.notify_owner(f"Не получилось поменять {field}: проверь, что у бота включено управление профилем.")

    def _dot_gpt(self, chat_id: int, conn_id: str, prompt: str) -> None:
        try:
            res = self.llm.generate([{"role": "user", "content": prompt}], self.DOT_GPT_SYSTEM)
            text = (res.text or "").strip()
        except Exception as exc:  # noqa: BLE001
            self.store.log_event("warn", "dot", f"gpt failed: {type(exc).__name__}")
            self.notify_owner("Модель сейчас не ответила на .gpt.")
            return
        if text:
            self._dot_send(chat_id, conn_id, text[:3500])

    def _is_telegram_auto_reply(self, chat_id: int, message: dict[str, Any], window: float = 4.0) -> bool:
        """Сообщение владельца пришло в пределах нескольких секунд после сообщения контакта: человек так быстро не печатает."""
        try:
            sent = float(message.get("date") or 0)
            if not sent:
                return False
            with self.store._lock:
                row = self.store.conn.execute(
                    "SELECT created_at FROM messages WHERE chat_id=? AND role='user' ORDER BY id DESC LIMIT 1",
                    (chat_id,),
                ).fetchone()
            if not row:
                return False
            last_user = float(row[0])
            return -2.0 <= sent - last_user <= window
        except Exception:  # noqa: BLE001
            return False

    def _handle_business(self, message: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
        chat = message.get("chat") or {}
        user = message.get("from") or {}
        chat_id = int(chat.get("id") or 0)
        user_id = int(user.get("id") or 0)
        conn_id = str(message.get("business_connection_id") or "")
        if not conn_id or self._verified_connection(conn_id) is None:
            result["action"] = "unknown_connection"  # not the owner's account: nothing is read, stored or answered
            return result
        kind = chat_kind(chat)
        title = chat.get("title") or chat.get("username") or user.get("first_name")
        row = self.store.ensure_chat(chat_id, kind if kind != "group" else str(chat.get("type")), title, self.cfg.default_group_mode)
        if conn_id:
            self.store.set_chat_connection(chat_id, conn_id)
        if user_id:
            self.store.upsert_user(user_id, user.get("username"), user.get("first_name"))
        self._remember_incoming(message)
        if self._try_dot_command(message, conn_id, chat_id, result):
            return result

        text = extract_text(message)
        quote = quoted_snippet(message)
        if quote:
            text = f"{quote}\n{text}".strip() if (text or "").strip() else quote
        if is_forwarded(message) and (text or "").strip():
            text = f"[переслали] {text}"
        if len(text) > 900:
            text = text[:900].rsplit(" ", 1)[0] + "\n[простыня, ответь коротко по началу]"
        owner_id = self.commands.owner_id()
        conn = self.store.get_connection(conn_id) if conn_id else None
        conn_ok = connection_can_reply(conn) if conn else bool(conn_id)
        now = time.time()
        auto_mode = str(row.get("auto_mode") or "auto")
        excluded = bool(row.get("excluded"))
        pause_until = float(row.get("pause_until") or 0)
        echo = is_ai_echo(message, self.bot_id)
        owner_msg = is_owner_outgoing(message, owner_id)
        if owner_msg and not echo and self._is_telegram_auto_reply(chat_id, message):
            # приветствие/«away»-сообщение Telegram уходит от имени владельца через секунду после первого
            # сообщения контакта: это не ручной ответ, паузу на 15 минут из него делать нельзя
            self.store.log_event("info", "skip_tg_auto_reply", f"chat={chat_id}")
            result["business_connection_id"] = conn_id
            result["chat_id"] = chat_id
            result["action"] = "skip_echo"
            return result

        result["business_connection_id"] = conn_id
        result["chat_id"] = chat_id

        decision = business_decision(
            global_auto=self.global_auto(),
            auto_mode=auto_mode,
            excluded=excluded,
            pause_until=pause_until,
            now=now,
            is_echo=echo,
            is_owner_msg=owner_msg,
            conn_ok=conn_ok,
        )
        if decision == "takeover":
            self._cancel_pending(chat_id)
            until = now + float(self.cfg.takeover_pause_sec)
            self.store.set_pause_until(chat_id, until)
            if text.strip():
                self.store.add_message(
                    chat_id,
                    "assistant",
                    text,
                    user_id=user_id,
                    tg_message_id=message.get("message_id"),
                    limit=self.cfg.memory_limit,
                )
                self.store.add_voice(text, source="owner")
            sticker = message.get("sticker") or {}
            if sticker.get("file_id"):
                self.store.add_sticker(
                    str(sticker["file_id"]),
                    unique_id=sticker.get("file_unique_id"),
                    emoji=sticker.get("emoji"),
                    source="owner",
                )
            self.store.log_event("info", "takeover", f"chat={chat_id} pause={int(self.cfg.takeover_pause_sec)}s")
            if self.twin is not None and text.strip():
                try:
                    contact = {
                        "id": chat.get("id"),
                        "first_name": chat.get("first_name") or chat.get("title"),
                        "username": chat.get("username"),
                    }
                    self.twin.observe_owner_reply(
                        chat_id, contact, text,
                        title=str(chat.get("first_name") or title or ""),
                        ts=float(message.get("date") or 0) or None,
                    )
                except Exception as exc:  # noqa: BLE001
                    self.store.log_event("warn", "twin", f"owner_reply: {exc}")
            result["action"] = "takeover"
            return result
        if decision != "reply":
            result["action"] = decision
            if decision != "skip_echo" and text.strip() and not owner_msg:
                self._record_skipped_incoming(
                    chat_id=chat_id,
                    user_id=user_id,
                    text=text,
                    title=str(title or chat_id),
                    decision=decision,
                    message=message,
                )
            return result
        if kind != "private":
            result["action"] = "skip_not_private"
            return result
        if is_stale_message(message):
            result["action"] = "skip_stale"
            self.store.log_event("info", "stale", f"chat={chat_id} date={message.get('date')}")
            self._notify_skip_once(chat_id, f"Старое сообщение от {title} не отвечено (пришло с большой задержкой).")
            return result
        if is_service_message(message):
            result["action"] = "skip_service"
            return result
        visual = extract_visual(message)
        voice = extract_voice(message)
        place = extract_place(message)
        if place:
            text = f"{place} {text}".strip() if text.strip() else place
        spoken = ""
        if voice:
            spoken = self._transcribe(message, voice)
            if spoken:
                text = spoken if not text.strip() else f"{spoken}\n{text}"
            elif not text.strip():
                text = "[голосовое, не разобрал — не выдумывай что там сказано]"
        if visual and visual.get("video_file_id"):
            heard = self._hear_video(str(visual["video_file_id"]))
            if heard:
                extra = f"[голос в видео: {heard}]"
                text = extra if not text.strip() else f"{text} {extra}"
        if visual and not text.strip():
            text = visual["label"]
        if not text.strip() and not visual and not voice:
            result["action"] = "empty"
            return result
        if is_low_content(text) and not visual and not voice:
            self.store.add_message(
                chat_id,
                "user",
                text,
                user_id=user_id,
                tg_message_id=message.get("message_id"),
                limit=self.cfg.memory_limit,
            )
            self._react(chat_id, message, conn_id, "👍")
            self.store.log_event("info", "skip_low_content", f"chat={chat_id} {title}: {text[:80]}")
            result["action"] = "skip_low_content"
            return result
        if is_laugh_only(text) and not visual and not voice:
            self.store.add_message(
                chat_id,
                "user",
                text,
                user_id=user_id,
                tg_message_id=message.get("message_id"),
                limit=self.cfg.memory_limit,
            )
            register = str(row.get("tone") or "") or guess_register(
                str(row.get("gender") or ""),
                text,
                name=str(title or user.get("first_name") or ""),
            )
            canned = laugh_reply(register)
            if canned:
                return self._send_canned(
                    chat_id, conn_id, canned, result, title, text, not self.dry_run()
                )
            self._react(chat_id, message, conn_id, "😂")
            self.store.log_event("info", "react_laugh", f"chat={chat_id} {title}: {text[:80]}")
            result["action"] = "react_laugh"
            return result
        if is_ack_only(text) and not visual and not voice:
            last = float(row.get("last_bot_ts") or 0)
            if last and (time.time() - last) < 180:
                self.store.add_message(
                    chat_id,
                    "user",
                    text,
                    user_id=user_id,
                    tg_message_id=message.get("message_id"),
                    limit=self.cfg.memory_limit,
                )
                self._react(chat_id, message, conn_id, "👍")
                result["action"] = "react_ack"
                return result
        if is_hype_only(text) and not visual and not voice:
            last = float(row.get("last_bot_ts") or 0)
            if last and (time.time() - last) < 180:
                self.store.add_message(
                    chat_id,
                    "user",
                    text,
                    user_id=user_id,
                    tg_message_id=message.get("message_id"),
                    limit=self.cfg.memory_limit,
                )
                self._react(chat_id, message, conn_id, "🔥" if str(row.get("tone") or "") in {"close", "soft"} else "👍")
                result["action"] = "react_hype"
                return result

        if visual and text.strip() and not text.startswith("["):
            text = f"{visual['label']} {text}".strip()

        if wants_silence(text):
            until = time.time() + 6 * 3600
            self.store.set_pause_until(chat_id, until)
            self.store.add_message(chat_id, "user", text, user_id=user_id, tg_message_id=message.get("message_id"), limit=self.cfg.memory_limit)
            self._react(chat_id, message, conn_id, "👍")
            self.notify_owner(f"Пауза 6ч · {title} ({chat_id}) сказал не писать.\n/resume {chat_id}")
            result["action"] = "paused_by_contact"
            return result

        if is_sincere_bot_question(text) and not visual:
            until = time.time() + 30 * 60
            self.store.set_pause_until(chat_id, until)
            self.store.add_message(chat_id, "user", text, user_id=user_id, tg_message_id=message.get("message_id"), limit=self.cfg.memory_limit)
            self.notify_owner(
                f"❓ {title} ({chat_id}) спрашивает, не бот ли ты: «{text[:160]}»\n"
                f"Я молчу в этом чате 30 мин — ответь сам. Вернуть меня: /resume {chat_id}"
            )
            result["action"] = "held_bot_question"
            return result

        if is_bot_probe(text) and not visual and not is_hostile(text):
            denial = bot_denial(str(row.get("tone") or "street"))
            self.store.add_message(
                chat_id, "user", text, user_id=user_id,
                tg_message_id=message.get("message_id"), limit=self.cfg.memory_limit,
            )
            return self._send_canned(
                chat_id, conn_id, denial, result, title, text, not self.dry_run()
            )

        if is_ping(text) and not visual:
            reply = ping_reply(str(row.get("tone") or "street"))
            self.store.add_message(
                chat_id, "user", text, user_id=user_id,
                tg_message_id=message.get("message_id"), limit=self.cfg.memory_limit,
            )
            return self._send_canned(
                chat_id, conn_id, reply, result, title, text, not self.dry_run()
            )

        if is_lone_question(text) and not visual:
            self.store.add_message(
                chat_id, "user", text, user_id=user_id,
                tg_message_id=message.get("message_id"), limit=self.cfg.memory_limit,
            )
            return self._send_canned(
                chat_id, conn_id, lone_q_reply(str(row.get("tone") or "street")), result, title, text, not self.dry_run()
            )

        hist = self.store.history(chat_id, 3)
        last_user = next((h.get("content") for h in reversed(hist) if h.get("role") == "user"), "")
        if last_user and last_user == text and not visual and (time.time() - float((hist[-1] or {}).get("created_at") or 0)) < 90:
            result["action"] = "duplicate_text"
            return result

        self.store.bump("messages_processed")
        album_extra = bool(message.get("media_group_id")) and not (message.get("caption") or message.get("text"))
        skip_hist = False
        if album_extra:
            last = self.store.history(chat_id, 1)
            if last and last[-1].get("role") == "user" and "[фото]" in str(last[-1].get("content") or ""):
                skip_hist = True
        if not skip_hist:
            self.store.add_message(
                chat_id,
                "user",
                text,
                user_id=user_id,
                tg_message_id=message.get("message_id"),
                limit=self.cfg.memory_limit,
            )
            for fact in extract_facts(text):
                mem = self.store.find_contact_memory(
                    user.get("first_name"), title, user.get("username"), tg_id=user_id or None
                )
                have = ((mem or {}).get("snippets") or "") + ((mem or {}).get("summary") or "")
                if fact.lower() in have.lower():
                    continue
                self.store.append_contact_exchange(
                    user.get("first_name"),
                    title,
                    user.get("username"),
                    them=f"(факт) {fact}",
                    me="ок",
                    tg_id=user_id or None,
                )

        if self.twin is not None:
            try:
                twin_hist = self.store.history(chat_id, self.cfg.memory_limit)
                wrote_last = bool(twin_hist) and twin_hist[-1].get("role") == "assistant"
                rt_msg = message.get("reply_to_message") or {}
                reply_target = extract_text(rt_msg) if rt_msg else ""
                self.twin.observe_incoming(
                    chat_id,
                    message.get("from") or {},
                    text,
                    twin_hist,
                    title=str(title or ""),
                    owner_wrote_last=wrote_last,
                    takeover_active=float(row.get("pause_until") or 0) > time.time(),
                    is_hostile=is_hostile(text),
                    reply_target=reply_target,
                    ts=float(message.get("date") or 0) or None,
                )
            except Exception as exc:  # noqa: BLE001
                self.store.log_event("warn", "twin", f"observe: {exc}")

        if needs_owner(text):
            self.store.bump("needs_owner")
            self.store.add_draft(chat_id, text, "", "needs_owner", conn_id)
            preview = text.replace("\n", " ")[:240]
            self.notify_owner(
                f"NEEDS_OWNER · чат {title or chat_id} ({chat_id})\n"
                f"Автоответ не отправлен.\n{preview}"
            )
            self.store.log_event("info", "needs_owner", f"chat={chat_id} len={len(text)}")
            result["action"] = "needs_owner"
            return result

        images = self._load_visual(message)
        burst = self._burst.get(chat_id) or {}
        prev_imgs = list(burst.get("images") or [])
        if is_fortune_intent(text):
            burst["images"] = []
        elif images:
            keys = {(p.get("b64") or "")[:48] for p in prev_imgs}
            for img in images:
                k = (img.get("b64") or "")[:48]
                if k and k not in keys:
                    prev_imgs.append(img)
                    keys.add(k)
            burst["images"] = prev_imgs[:4]
        else:
            burst["images"] = prev_imgs
        old_text = str(burst.get("text") or "")
        if text.strip() and text.strip() not in old_text:
            text = f"{old_text}\n{text}".strip() if old_text else text
        elif old_text:
            text = old_text
        parts = [ln for ln in text.splitlines() if ln.strip()]
        if len(parts) > 8:
            text = "\n".join(parts[-6:])
        if message.get("media_group_id"):
            burst["album"] = True
        burst.update(
            {
                "message": message,
                "text": text,
                "title": str(title or chat_id),
                "conn_id": conn_id,
                "user_id": user_id,
                "row": self.store.get_chat(chat_id) or row,
            }
        )
        self._burst[chat_id] = burst

        delay = self._delay_sec(hot=self._dialog_is_hot(chat_id))
        if burst.get("album") or message.get("media_group_id"):
            delay = max(delay, 2.2 if delay > 0 else 0.0)
        live_allowed = not self.dry_run()
        burst["live_allowed"] = live_allowed
        self._burst[chat_id] = burst
        if delay <= 0:
            with self._chat_locks[chat_id]:
                if not self._still_should_reply(chat_id):
                    result["action"] = "cancelled"
                    self._burst.pop(chat_id, None)
                    return result
                return self._generate_business_reply(chat_id, result, token=None)
        self._cancel_pending(chat_id)
        cancel = threading.Event()
        token = object()
        with self._jobs_lock:
            self._jobs[chat_id] = {"cancel": cancel, "token": token, "started": time.time()}

        def worker() -> None:
            try:
                if cancel.wait(delay):
                    return
                with self._chat_locks[chat_id]:
                    with self._jobs_lock:
                        job = self._jobs.get(chat_id)
                        if not job or job.get("token") is not token:
                            return
                        job["started"] = time.time()
                    if not self._still_should_reply(chat_id):
                        self.store.add_draft(chat_id, text, "", "cancelled", conn_id)
                        self._burst.pop(chat_id, None)
                        return
                    self._generate_business_reply(chat_id, result, token=token)
            except Exception as exc:
                self.store.log_event("error", "worker", str(exc))
            finally:
                with self._jobs_lock:
                    job = self._jobs.get(chat_id)
                    if job and job.get("token") is token:
                        self._jobs.pop(chat_id, None)

        threading.Thread(target=worker, daemon=True, name=f"autoreply-reply-{chat_id}").start()
        result["action"] = "scheduled"
        return result

    def _notify_skip_once(self, chat_id: int, text: str) -> None:
        now = time.time()
        last = self._skip_notify.get(chat_id, 0.0)
        if now - last < 45:
            return
        self._skip_notify[chat_id] = now
        self.notify_owner(text)

    def _send_canned(
        self,
        chat_id: int,
        conn_id: str,
        draft: str,
        result: dict[str, Any],
        title: Any,
        incoming: str,
        live: bool,
    ) -> dict[str, Any]:
        if self.dry_run() or not live:
            self.store.add_draft(chat_id, incoming, draft, "dry_run", conn_id)
            self.notify_owner(f"DRY RUN · {title} ({chat_id})\nВходящее: {incoming[:160]}\nЧерновик: {draft}")
            result["action"] = "dry_run"
            result["draft"] = draft
            return result
        try:
            self.telegram.send_message(chat_id, draft, business_connection_id=conn_id)
        except Exception as exc:
            self._notify_skip_once(chat_id, f"Не смог отправить ответ {title}: {str(exc)[:160]}")
            result["action"] = "error"
            result["error"] = str(exc)
            return result
        self.store.add_message(chat_id, "assistant", draft, user_id=self.bot_id, limit=self.cfg.memory_limit)
        self.store.touch_bot_reply(chat_id)
        self.store.bump("replies_sent")
        result["action"] = "replied_canned"
        result["draft"] = draft
        return result

    def _react(self, chat_id: int, message: dict[str, Any], conn_id: str, emoji: str) -> None:
        if self.dry_run():
            return
        mid = message.get("message_id")
        if not mid:
            return
        try:
            self.telegram.set_message_reaction(chat_id, int(mid), emoji, conn_id or None)
        except Exception as exc:
            self.store.log_event("warn", "react", str(exc))

    def _pulse_typing(self, chat_id: int, conn_id: str, stop: threading.Event) -> None:
        while not stop.wait(4.0):
            try:
                self.telegram.send_chat_action(chat_id, "typing", business_connection_id=conn_id)
            except Exception:
                return

    def _record_skipped_incoming(
        self,
        chat_id: int,
        user_id: int,
        text: str,
        title: str,
        decision: str,
        message: dict[str, Any],
    ) -> None:
        self.store.add_message(
            chat_id,
            "user",
            text,
            user_id=user_id,
            tg_message_id=message.get("message_id"),
            limit=self.cfg.memory_limit,
        )
        preview = text.replace("\n", " ")[:160]
        self.store.log_event("info", decision, f"chat={chat_id} {title}: {preview}")
        if decision == "skip_takeover_window":
            self._notify_skip_once(
                chat_id,
                f"Входящее от {title} пропущено — ты сам писал в этот чат, поэтому ИИ молчит 15 минут.\n"
                f"{preview}\n"
                f"Снять паузу: /resume {chat_id}",
            )
        elif decision in {"skip_paused", "skip_excluded", "skip_manual", "skip_global_off"}:
            self._notify_skip_once(
                chat_id,
                f"Входящее от {title} не отвечено ({decision}).\n{preview}",
            )

    def _send_sticker_reply(
        self,
        chat_id: int,
        conn_id: str,
        emoji: str | None,
        text: str,
        title: str,
        result: dict[str, Any],
    ) -> dict[str, Any] | None:
        file_id = self.store.pick_sticker(emoji)
        if not file_id:
            return None
        if self.dry_run():
            self.store.add_draft(chat_id, text, "[стикер]", "dry_run", conn_id)
            self.notify_owner(
                f"DRY RUN · чат {title} ({chat_id})\n"
                f"Входящее: стикер {emoji or ''}\n"
                f"Черновик: [стикер]\n"
                f"Собеседнику не отправлено. Живые ответы: /dryrun off"
            )
            result["action"] = "dry_run"
            result["draft"] = "[стикер]"
            return result
        try:
            self.telegram.send_sticker(chat_id, file_id, business_connection_id=conn_id)
        except Exception as exc:
            self.store.log_event("warn", "sticker", str(exc))
            return None
        self.store.add_message(chat_id, "assistant", "[стикер]", user_id=self.bot_id, limit=self.cfg.memory_limit)
        self.store.touch_bot_reply(chat_id)
        self.store.bump("replies_sent")
        result["action"] = "replied"
        result["sticker"] = file_id
        return result

    def _generate_business_reply(self, chat_id: int, result: dict[str, Any], token: object | None = None) -> dict[str, Any]:
        burst = dict(self._burst.pop(chat_id, None) or {})
        message = burst.get("message") or {}
        text = str(burst.get("text") or "")
        title = str(burst.get("title") or chat_id)
        conn_id = str(burst.get("conn_id") or "")
        row = self.store.get_chat(chat_id) or burst.get("row") or {}
        live_allowed = bool(burst.get("live_allowed", True))
        images = burst.get("images") or []
        sticker_in = message.get("sticker") or {}
        sticker_only = bool(sticker_in.get("file_id")) and not bool(
            (message.get("text") or message.get("caption") or "").strip()
        )
        if sticker_only:
            # Содержимое стикера бот не видит, известно только эмодзи. Раньше на любой стикер уходил случайный
            # из библиотеки (201 из 208 без эмодзи), а «реакции» в бизнес-чатах Bot API не умеет (молча терялись).
            last = float(row.get("last_bot_ts") or 0)
            prev = self.store.history(chat_id, 3)
            answered = any(m.get("role") == "assistant" for m in prev[-2:])
            if last and (time.time() - last) < 25 and answered:
                result["action"] = "skip_sticker_flood"
                return result
            sticker_register = str(row.get("tone") or "") or guess_register(
                str(row.get("gender") or ""), text, name=str(title or "")
            )
            kind, payload = sticker_answer(sticker_in.get("emoji"), sticker_register)
            if kind == "sticker":
                file_id = self.store.sticker_with_emoji(payload)
                if file_id:
                    sent = self._send_sticker_reply(chat_id, conn_id, payload, text, title, result)
                    if sent:
                        return sent
                kind, payload = "text", "привет"
            if kind == "text":
                return self._send_canned(
                    chat_id, conn_id, payload, result, title, text or "[стикер]", live_allowed and not self.dry_run()
                )
            if kind == "skip":
                self.store.log_event("info", "skip_sticker", f"chat={chat_id} {title}: {text[:40]}")
                self._notify_skip_once(
                    chat_id, f"Стикер от {title} не отвечен: тон чата «{sticker_register}», бот молчит на стикеры."
                )
                result["action"] = "skip_sticker"
                return result
            # kind == "llm": грустный стикер — пусть ответит модель по эмодзи в истории
        history = self.store.history(chat_id, self.cfg.memory_limit)
        messages = self._history_payload(row, history)
        sender = message.get("from") or {}
        stored_gender = str(row.get("gender") or "")
        owner_lines = [str(m.get("content") or "") for m in history if m.get("role") == "assistant"]
        spoken = infer_spoken_gender(text, owner_lines[-1] if owner_lines else "")
        if spoken in {"female", "male"}:
            gender = spoken
        elif stored_gender in {"female", "male"}:
            gender = stored_gender
        else:
            gender = guess_contact_gender(sender.get("first_name"), sender.get("username"))
        if gender in {"female", "male"} and stored_gender != gender:
            self.store.set_chat_profile(chat_id, gender=gender)
        stored_tone = str(row.get("tone") or "")
        guessed_reg = guess_register(
            gender, text, owner_lines, name=str(title or sender.get("first_name") or "")
        )
        if stored_tone in {"close", "dry", "family"}:
            register = stored_tone
        elif guessed_reg == "family":
            register = "family"
            self.store.set_chat_profile(chat_id, tone="family")
        elif guessed_reg == "dry":
            register = "dry"
            self.store.set_chat_profile(chat_id, tone="dry")
        elif guessed_reg == "close":
            register = "close"
        elif stored_tone:
            register = stored_tone
        else:
            register = guessed_reg
        if images:
            self._react(chat_id, message, conn_id, photo_reaction(register, text))
        persona = (row.get("persona") or self.cfg.system_prompt).rstrip()
        persona = persona.replace("Не выдумывай про тело, секс и встречи.", "")
        persona = f"{persona}\n{contact_persona_suffix(sender.get('first_name'), sender.get('username'), gender, register)}"
        mem = self.store.find_contact_memory(
            sender.get("first_name"),
            title,
            sender.get("username"),
            tg_id=int(burst.get("user_id") or 0) or None,
        )
        mem_prompt = self.store.memory_prompt(mem)
        if mem_prompt:
            persona = f"{persona}\n{mem_prompt}"
            if not (row.get("summary") or "").strip() and mem and mem.get("summary"):
                self.store.set_summary(chat_id, str(mem.get("summary"))[:500])
            if not (row.get("tone") or "") and mem and "близкий контакт" in (mem.get("snippets") or "") + (mem.get("summary") or ""):
                self.store.set_chat_profile(chat_id, gender="female", relation="gf", tone="close")
                register = "close"
                gender = gender if gender in {"female", "male"} else "female"
        card = style_for_register(self.store.get_setting("style_card") or "", register)
        if card:
            bits = [ln for ln in card.splitlines() if ln.strip()]
            head = [ln for ln in bits if not ln.startswith("-")][:2]
            ex = [ln for ln in bits if ln.startswith("-")][:4]
            card = "\n".join(head + ex)
        topic = topic_hint(history)
        if topic:
            persona = f"{persona}\n{topic}"
        last_user_ts = 0.0
        for item in reversed(history):
            if item.get("role") == "user":
                last_user_ts = float(item.get("created_at") or 0)
                break
        if last_user_ts and time.time() - last_user_ts > 5 * 86400:
            persona += "\nдавно не писали: коротко здарова."
        elif not history:
            persona += "\nпочти первое сообщение: коротко."
        goods = self.store.rated_lines("good", chat_id, 4)
        bads = self.store.rated_lines("bad", chat_id, 4)
        rated = rating_block(goods, bads)
        if rated:
            persona = f"{persona}\n{rated}"
        try:
            tool = gather_tools(
                text,
                contact_name=str(sender.get("first_name") or ""),
                has_image=bool(images),
            )
        except Exception as exc:
            self.store.log_event("warn", "tools", str(exc))
            tool = {"used": [], "block": "", "fortune": False, "web": False, "photo": False}
        if tool.get("block"):
            persona = f"{persona}\n{TOOL_RULES}\n{tool['block']}"
        stock = None
        if tool.get("photo"):
            try:
                stock = search_stock_photo(text)
            except Exception as exc:
                self.store.log_event("warn", "photo", str(exc))
                stock = None
            if stock:
                persona += "\nфотка найдена, можно кинуть молча или коротко."
            else:
                persona += "\nфотка не нашлась, не ври что кинул."
        if images and not tool.get("fortune"):
            # текстовая модель картинок не видит: видящая модель описывает фото, ответ строится по описанию
            try:
                photo_desc = self.llm.describe_image(images)
            except Exception:  # noqa: BLE001 — без описания ответим как раньше
                photo_desc = ""
            if photo_desc:
                persona += f"\nна фото (описание): {photo_desc}. Отреагируй на то, что на фото, коротко, как в личке."
                # в конце длинного системного промпта описание терялось («Зацени» -> «Нейронка?»): кладём его в само сообщение
                for m in reversed(messages):
                    if m.get("role") == "user":
                        m["content"] = f"{m.get('content') or ''}\n(на фото: {photo_desc})".strip()
                        break
                images = []
        if images and meme_hint(text):
            persona += "\nмем: смотри картинку."
        if len(images or []) > 1:
            persona += "\nнесколько фото: один ответ."
        fortune = bool(tool.get("fortune"))
        user_recent = [str(m.get("content") or "") for m in history if m.get("role") == "user"]
        joke = is_joke_thread(text, user_recent, register)
        if (self.store.get_setting("owner_facts_ver") or "") != "5":
            self.store.set_setting("owner_facts", DEFAULT_OWNER_FACTS)
            self.store.set_setting("owner_facts_ver", "5")
        facts = (self.store.get_setting("owner_facts") or "").strip() or DEFAULT_OWNER_FACTS
        try:
            shots = self.fewshot.block(
                text,
                contact=str(sender.get("first_name") or title or ""),
                register=register,
                k=5,
                gender=gender,
            )
        except Exception as exc:  # примеры вторичны: сбой не должен ронять ответ
            self.store.log_event("warn", "fewshot", str(exc))
            shots = ""
        tail = "\n".join(
            x for x in (
                card,
                shots,
                PERSONA_LOCK,
                "факты обо мне:\n" + facts[:1400],
                clock_hint(),
                turn_logic(text, register, owner_lines[-1] if owner_lines else ""),
                "тупой рофл: одной фразой держи бит." if joke else "",
            ) if x
        )
        persona = f"{persona}\n{tail}"
        t0 = time.time()
        wide, nlines = (900, 8) if fortune else (520, 6)
        mid = int(message.get("message_id") or 0)
        if conn_id and mid:
            try:
                self.telegram.read_business_message(conn_id, chat_id, mid)
            except Exception:
                pass
        stop_type = threading.Event()
        if float(self.cfg.reply_delay_max or 0) > 0:
            threading.Thread(
                target=self._pulse_typing,
                args=(chat_id, conn_id, stop_type),
                daemon=True,
            ).start()
        try:
            packed = list(messages)
            llm_result = self.llm.generate(packed, persona, images=None if fortune else (images or None))
            draft = sanitize_reply(llm_result.text, max_chars=wide, max_lines=nlines)
            local = str(getattr(self.llm, "llm_primary", "local") or "local") != "grok"
            if is_leak_reply(draft) or is_bad_reply(draft):
                retry_messages = list(messages) + [
                    {"role": "assistant", "content": draft},
                    {"role": "user", "content": REWRITE_NO_LEAK},
                ]
                llm_result = self.llm.generate(retry_messages, persona)
                draft = sanitize_reply(llm_result.text, max_chars=wide, max_lines=nlines)
            if gender == "female" or register in {"soft", "close"}:
                if has_male_address(draft) and not local:
                    retry_messages = list(messages) + [
                        {"role": "assistant", "content": draft},
                        {"role": "user", "content": REWRITE_GENDER},
                    ]
                    llm_result = self.llm.generate(retry_messages, persona)
                    draft = sanitize_reply(llm_result.text, max_chars=wide, max_lines=nlines)
                draft = strip_male_address(draft)
            draft = polish_draft(
                draft,
                gender=gender,
                register=register,
                recent=owner_lines[-3:],
                allow_long=fortune,
                name=str(sender.get("first_name") or ""),
            )
            draft = strip_killjoy(draft)
            draft = strip_pushback(draft, register)
            draft = strip_filler_bubbles(draft)
            draft = strip_echo(draft, text)
            draft = drop_survey(
                draft,
                incoming=text,
                last_bot=owner_lines[-1] if owner_lines else "",
                recent=owner_lines[-3:],
            )
            draft = strip_invented(draft, text)
            opener = repeated_opener(draft, owner_lines[-3:])
            if opener and not fortune and not local:
                retry_messages = list(messages) + [
                    {"role": "assistant", "content": draft},
                    {"role": "user", "content": f"не начинай с «{opener}», другая первая фраза, та же мысль."},
                ]
                llm_result = self.llm.generate(retry_messages, persona)
                draft = polish_draft(
                    sanitize_reply(llm_result.text, max_chars=wide, max_lines=nlines),
                    gender=gender,
                    register=register,
                    recent=owner_lines[-3:],
                    allow_long=fortune,
                    name=str(sender.get("first_name") or ""),
                )
            issues = critic_issues(draft, gender=gender, register=register, recent=owner_lines[-3:], incoming=text)
            if fortune:
                issues = [i for i in issues if i != "long"]
            if issues and not local:
                retry_messages = list(messages) + [
                    {"role": "assistant", "content": draft},
                    {"role": "user", "content": REWRITE_CRITIC},
                ]
                llm_result = self.llm.generate(retry_messages, persona)
                draft = polish_draft(
                    sanitize_reply(llm_result.text, max_chars=wide, max_lines=nlines),
                    gender=gender,
                    register=register,
                    recent=owner_lines[-3:],
                    allow_long=fortune,
                    name=str(sender.get("first_name") or ""),
                )
            draft = strip_killjoy(draft)
            draft = strip_pushback(draft, register)
            draft = strip_filler_bubbles(draft)
            draft = strip_echo(draft, text)
            draft = drop_survey(
                draft,
                incoming=text,
                last_bot=owner_lines[-1] if owner_lines else "",
                recent=owner_lines[-3:],
            )
            draft = strip_invented(draft, text)

            def _regen_calm(hint: str, _draft: str = draft) -> str:
                again = self.llm.generate(
                    list(messages) + [{"role": "assistant", "content": _draft}, {"role": "user", "content": hint}],
                    persona,
                )
                return polish_draft(
                    sanitize_reply(again.text, max_chars=wide, max_lines=nlines),
                    gender=gender,
                    register=register,
                    recent=owner_lines[-3:],
                    allow_long=fortune,
                    name=str(sender.get("first_name") or ""),
                )

            if not fortune:
                draft = finalize_style(draft, text, register, regen=_regen_calm, recent=owner_lines[-4:])
                draft = casual_lowercase(draft, register)
        except LLMUnavailable as exc:
            self.store.log_event("error", "llm", str(exc))
            self.notify_owner(f"Модель недоступна, ответ в чат {title} ({chat_id}) не отправлен.\n{redact(str(exc))}")
            result["action"] = "llm_unavailable"
            result["error"] = redact(str(exc))
            return result
        finally:
            stop_type.set()

        self.last_latency_ms = int((time.time() - t0) * 1000)
        self.store.bump("replies_generated")
        if not (draft or "").strip() or is_bad_reply(draft) or is_leak_reply(draft):
            if register == "dry" or is_joke_thread(text, register=register):
                draft = dry_punch()
            else:
                self.store.log_event(
                    "warn",
                    "quality",
                    f"chat={chat_id} provider={llm_result.provider} rejected: {draft[:160]}",
                )
                self.notify_owner(
                    f"Ответ в чат {title} не отправлен — модель выдала мусор.\n"
                    f"Входящее: {text.replace(chr(10), ' ')[:160]}\n"
                    f"Черновик: {draft[:240]}"
                )
                self.store.add_draft(chat_id, text, draft, "rejected_quality", conn_id)
                result["action"] = "rejected_quality"
                result["draft"] = draft
                return result
        result["provider"] = llm_result.provider
        result["fallback"] = llm_result.used_fallback
        result["model"] = llm_result.model
        result["latency_ms"] = self.last_latency_ms

        if not (draft or "").strip():
            result["action"] = "empty_draft"
            return result

        if not self._reply_still_valid(chat_id, token):
            self.store.add_draft(chat_id, text, draft, "cancelled", conn_id)
            result["action"] = "cancelled"
            result["draft"] = draft
            return result
        last_out = ""
        for item in reversed(history):
            if item.get("role") == "assistant":
                last_out = str(item.get("content") or "")
                break
        if (
            float(self.cfg.reply_delay_max or 0) > 0
            and last_out
            and last_out.strip().lower() == (draft or "").strip().lower()
        ):
            result["action"] = "skip_clone"
            self.store.log_event("info", "clone", f"chat={chat_id}")
            return result

        if self.dry_run() or not live_allowed:
            self.store.add_draft(chat_id, text, draft, "dry_run", conn_id)
            self.store.add_message(
                chat_id,
                "assistant",
                draft,
                user_id=self.bot_id,
                limit=self.cfg.memory_limit,
            )
            if not is_junk_line(draft) and not is_leak_reply(draft):
                self.store.append_contact_exchange(
                    sender.get("first_name"),
                    title,
                    sender.get("username"),
                    them=text,
                    me=draft,
                    tg_id=int(burst.get("user_id") or 0) or None,
                )
            preview_in = text.replace("\n", " ")[:200]
            preview_out = " / ".join(burst_chat(draft, fortune=fortune or joke or register == "dry"))[:400]
            used = ",".join(tool.get("used") or []) or "нет"
            issues = critic_issues(draft, gender=gender, register=register, recent=owner_lines[-3:], incoming=text)
            mem = self.store.memory_count(chat_id)
            photo_note = " · фото:да" if stock else ""
            self.notify_owner(
                f"DRY RUN · {title} ({chat_id}) · {register}/{gender}\n"
                f"Входящее: {preview_in}\n"
                f"Черновик: {preview_out}\n"
                f"инструменты: {used} · память: {mem} · critic: {','.join(issues) or 'ok'} · {self.last_latency_ms}мс{photo_note}\n"
                f"Собеседнику не отправлено. Живые ответы: /dryrun off"
            )
            self.store.log_event("info", "dry_run", f"chat={chat_id} provider={llm_result.provider} ms={self.last_latency_ms}")
            result["action"] = "dry_run"
            result["draft"] = draft
            self._burst.pop(chat_id, None)
            return result

        try:
            extra = 0.0
            if float(self.cfg.reply_delay_max or 0) > 0:
                extra = min(2.8, max(0.0, len(draft) / 50))
                if extra:
                    time.sleep(extra)
            self.telegram.send_chat_action(chat_id, "typing", business_connection_id=conn_id)
            parts = burst_chat(draft, fortune=fortune or joke or register == "dry")
            quoted = bool(message.get("reply_to_message"))
            reply_to = message.get("message_id") if quoted else None
            for i, part in enumerate(parts):
                if i:
                    time.sleep(0.45 + random.random() * 0.9)
                    self.telegram.send_chat_action(chat_id, "typing", business_connection_id=conn_id)
                    reply_to = None
                for attempt in range(3):
                    try:
                        self.telegram.send_message(
                            chat_id,
                            part,
                            reply_to=reply_to,
                            business_connection_id=conn_id,
                        )
                        break
                    except Exception as send_exc:
                        # Telegram sometimes answers 403 "can't initiate conversation" in a business chat: retry
                        if attempt == 2 or "403" not in str(send_exc):
                            if i:  # earlier bubbles are already out: don't lose the whole reply over the last one
                                self.store.log_event("warn", "send_bubble", f"chat={chat_id} {send_exc}")
                                break
                            raise
                        self.store.log_event("warn", "send_retry", f"chat={chat_id} try={attempt + 1} {send_exc}")
                        time.sleep(2.0 + attempt * 2)
            if stock and stock.get("bytes"):
                try:
                    self.telegram.send_photo(
                        chat_id,
                        stock["bytes"],
                        business_connection_id=conn_id,
                    )
                except Exception as exc:
                    self.store.log_event("warn", "send_photo", str(exc))
            self.store.add_message(
                chat_id,
                "assistant",
                draft,
                user_id=self.bot_id,
                limit=self.cfg.memory_limit,
            )
            if not is_junk_line(draft) and not is_leak_reply(draft):
                self.store.append_contact_exchange(
                    sender.get("first_name"),
                    title,
                    sender.get("username"),
                    them=text,
                    me=draft,
                    tg_id=int(burst.get("user_id") or 0) or None,
                )
            self.store.touch_bot_reply(chat_id)
            self.store.bump("replies_sent")
            self.store.log_event(
                "info",
                "reply",
                f"chat={chat_id} conn={conn_id[:8]} provider={llm_result.provider} ms={self.last_latency_ms}",
            )
            self._maybe_summarize(chat_id)
        except Exception as exc:
            self.last_error = redact(str(exc))
            self.store.log_event("error", "send", f"chat={chat_id} {exc}")
            self.notify_owner(f"Не удалось отправить ответ в чат {chat_id}: {redact(str(exc))}")
            result["action"] = "error"
            result["error"] = redact(str(exc))
            return result
        result["action"] = "replied"
        self._burst.pop(chat_id, None)
        return result

    def _generate_and_send(
        self,
        chat_id: int,
        user_id: int,
        text: str,
        row: dict[str, Any],
        message: dict[str, Any],
        result: dict[str, Any],
        business_connection_id: str | None,
        as_persona: bool,
    ) -> dict[str, Any]:
        self.store.add_message(
            chat_id,
            "user",
            text,
            user_id=user_id,
            tg_message_id=message.get("message_id"),
            limit=self.cfg.memory_limit,
        )
        history = self.store.history(chat_id, self.cfg.memory_limit)
        messages = self._history_payload(row, history)
        persona = row.get("persona") or self.cfg.system_prompt
        if not as_persona:
            persona = self.cfg.system_prompt
        self.telegram.send_chat_action(chat_id, "typing", business_connection_id=business_connection_id)
        try:
            llm_result = self.llm.generate(messages, persona)
        except LLMUnavailable as exc:
            self.store.log_event("error", "llm", str(exc))
            if business_connection_id:
                self.notify_owner(f"Ollama недоступна, чат {chat_id}: {exc}")
            else:
                self.telegram.answer_unavailable(chat_id, message.get("message_id"), str(exc))
            result["action"] = "llm_unavailable"
            result["error"] = str(exc)
            return result
        self.telegram.send_message(
            chat_id,
            llm_result.text,
            reply_to=message.get("message_id") if not business_connection_id else None,
            business_connection_id=business_connection_id,
        )
        self.store.add_message(chat_id, "assistant", llm_result.text, user_id=self.bot_id, limit=self.cfg.memory_limit)
        self.store.touch_bot_reply(chat_id)
        self.store.log_event(
            "info",
            "reply",
            f"chat={chat_id} provider={llm_result.provider} fallback={llm_result.used_fallback}",
        )
        result["action"] = "replied"
        result["provider"] = llm_result.provider
        result["fallback"] = llm_result.used_fallback
        return result

    def _load_visual(self, message: dict[str, Any]) -> list[dict[str, str]]:
        visual = extract_visual(message)
        if not visual:
            return []
        if visual.get("kind") == "file":
            return []
        out: list[dict[str, str]] = []
        video_id = str(visual.get("video_file_id") or "")
        if video_id and visual.get("kind") in {"video", "animation"}:
            frames = self._video_frames(video_id, visual.get("kind") or "video")
            if frames:
                return frames
        try:
            info = self.telegram.get_file(visual["file_id"])
            path = str((info or {}).get("file_path") or "")
            size = int((info or {}).get("file_size") or 0)
            if size > 8_000_000:
                self.store.log_event("warn", "media", f"skip large file {size} kind={visual['kind']}")
                return []
            raw = self.telegram.download_file(path)
            local = str(getattr(self.llm, "llm_primary", "local") or "local") != "grok"
            raw = reencode_jpeg(raw, max_w=512 if local else 1024)
            if not raw:
                self.store.log_event("warn", "media", f"bad image kind={visual.get('kind')}")
                return []
            out.append(
                {
                    "mime": "image/jpeg",
                    "b64": base64.b64encode(raw).decode("ascii"),
                    "kind": visual["kind"],
                }
            )
            return out
        except Exception as exc:
            self.store.log_event("warn", "media", f"{visual.get('kind')}: {exc}")
            return []

    def _video_frames(self, file_id: str, kind: str) -> list[dict[str, str]]:
        try:
            info = self.telegram.get_file(file_id)
            path = str((info or {}).get("file_path") or "")
            size = int((info or {}).get("file_size") or 0)
            if size > 16_000_000:
                return []
            raw = self.telegram.download_file(path)
            suffix = ".mp4"
            lowered = path.lower()
            if lowered.endswith(".webm"):
                suffix = ".webm"
            elif lowered.endswith(".mov"):
                suffix = ".mov"
            elif lowered.endswith(".gif"):
                suffix = ".gif"
            frames = extract_video_jpegs(raw, suffix=suffix, count=1 if str(getattr(self.llm, "llm_primary", "local") or "local") != "grok" else 3)
            out = []
            for i, frame in enumerate(frames):
                out.append(
                    {
                        "mime": "image/jpeg",
                        "b64": base64.b64encode(frame).decode("ascii"),
                        "kind": f"{kind}-frame{i}",
                    }
                )
            return out
        except Exception as exc:
            self.store.log_event("warn", "video", str(exc))
            return []

    def _transcribe(self, message: dict[str, Any], voice: dict[str, str]) -> str:
        try:
            info = self.telegram.get_file(voice["file_id"])
            path = str((info or {}).get("file_path") or "")
            size = int((info or {}).get("file_size") or 0)
            if size > 8_000_000:
                return ""
            raw = self.telegram.download_file(path)
            if not raw:
                return ""
            name = path.rsplit("/", 1)[-1] or "voice.ogg"
            mime = voice.get("mime") or "audio/ogg"
            fn = getattr(self.llm, "transcribe", None)
            if not callable(fn):
                return ""
            return str(fn(raw, filename=name, mime=mime) or "").strip()
        except Exception as exc:
            self.store.log_event("warn", "voice", str(exc))
            return ""

    def _hear_video(self, file_id: str) -> str:
        try:
            info = self.telegram.get_file(file_id)
            path = str((info or {}).get("file_path") or "")
            size = int((info or {}).get("file_size") or 0)
            if size > 16_000_000:
                return ""
            raw = self.telegram.download_file(path)
            suffix = ".mp4"
            lowered = path.lower()
            if lowered.endswith(".webm"):
                suffix = ".webm"
            elif lowered.endswith(".ogg"):
                suffix = ".ogg"
            wav = extract_audio_wav(raw, suffix=suffix)
            if not wav:
                return ""
            fn = getattr(self.llm, "transcribe", None)
            if not callable(fn):
                return ""
            return str(fn(wav, filename="clip.wav", mime="audio/wav") or "").strip()[:400]
        except Exception as exc:
            self.store.log_event("warn", "video-audio", str(exc))
            return ""

    def _history_payload(self, row: dict[str, Any], history: list[dict[str, Any]]) -> list[dict[str, str]]:
        messages: list[dict[str, str]] = []
        summary = (row.get("summary") or "").strip()
        for item in history:
            if item.get("role") not in {"user", "assistant"}:
                continue
            content = str(item.get("content") or "")
            if item["role"] == "assistant" and (is_junk_line(content) or is_leak_reply(content)):
                continue
            if len(content) > 280:
                content = content[:280].rsplit(" ", 1)[0] + "…"
            if messages and messages[-1].get("content") == content:
                continue
            messages.append({"role": item["role"], "content": content})
        if summary and not is_junk_line(summary):
            # сводка идёт префиксом к первой реплике собеседника, без выдуманного хода «ассистента: ок»
            note = f"[что было раньше в переписке: {summary}]"
            if messages and messages[0]["role"] == "user":
                messages[0] = {"role": "user", "content": f"{note}\n{messages[0]['content']}"}
            else:
                messages.insert(0, {"role": "user", "content": note})
        return messages

    def _maybe_summarize(self, chat_id: int) -> None:
        row = self.store.get_chat(chat_id) or {}
        count = self.store.memory_count(chat_id)
        last = float(row.get("last_summary_at") or 0)
        if count < 16 or (time.time() - last) < 120:
            return
        history = self.store.history(chat_id, self.cfg.memory_limit)
        blob = "\n".join(f"{'я' if m['role'] == 'assistant' else 'они'}: {m['content']}" for m in history[:-4])
        if len(blob) < 80:
            return
        try:
            result = self.llm.generate(
                [{"role": "user", "content": blob[:3500]}],
                "Это переписка владелец («я») с собеседником («они»). Перескажи в 3-4 коротких предложениях: "
                "о чём говорили, договорённости, настроение. Только факты, без домыслов, не называй никого ассистентом или ботом.",
            )
            text = (result.text or "").strip()
            if text:
                self.store.set_summary(chat_id, text[:1500])
        except Exception as exc:
            self.store.log_event("warn", "summary", str(exc))

    HOT_DIALOG_SEC = 150.0

    def _dialog_is_hot(self, chat_id: int) -> bool:
        """The bot answered this chat a moment ago: the person is typing back fast, so a long pause looks like a freeze."""
        row = self.store.get_chat(chat_id) or {}
        last = float(row.get("last_bot_ts") or 0)
        return last > 0 and (time.time() - last) < self.HOT_DIALOG_SEC

    def _delay_sec(self, hot: bool = False) -> float:
        lo = max(0.0, float(self.cfg.reply_delay_min))
        hi = max(lo, float(self.cfg.reply_delay_max))
        if hot and hi > 0:
            lo, hi = min(lo, 0.6), min(hi, 2.0)
        if hi <= 0:
            return 0.0
        return float(self._rng.uniform(lo, hi))

    def _still_should_reply(self, chat_id: int) -> bool:
        if not self.global_auto():
            return False
        row = self.store.get_chat(chat_id) or {}
        mode = str(row.get("auto_mode") or "auto")
        if row.get("excluded") or mode in {"paused", "exclude", "off"}:
            return False
        if float(row.get("pause_until") or 0) > time.time():
            return False
        return True

    def _reply_still_valid(self, chat_id: int, token: object | None) -> bool:
        if not self._still_should_reply(chat_id):
            return False
        if token is None:
            return True
        with self._jobs_lock:
            job = self._jobs.get(chat_id)
            if not (job and job.get("token") is token):
                return False
            started = float(job.get("started") or 0)
            if started and (time.time() - started) > 90:
                return False
            return True

    def _cancel_pending(self, chat_id: int) -> None:
        with self._jobs_lock:
            job = self._jobs.pop(chat_id, None)
        if job and job.get("cancel"):
            job["cancel"].set()

    def _cancel_all_pending(self) -> None:
        with self._jobs_lock:
            jobs = list(self._jobs.values())
            self._jobs.clear()
        for job in jobs:
            cancel = job.get("cancel")
            if cancel:
                cancel.set()

    def poll_forever(self, stop: Callable[[], bool] | None = None) -> None:
        offset_raw = self.store.get_setting("update_offset", "0") or "0"
        try:
            offset = int(offset_raw)
        except ValueError:
            offset = 0
        self.running = True
        backoff = 1.0
        while self.running and not (stop and stop()):
            try:
                updates = self.telegram.get_updates(offset if offset else None, timeout=self.cfg.poll_timeout_sec)
                self.last_poll_at = time.time()
                self.last_error = ""
                backoff = 1.0
                self._polls += 1
                if self._polls % 80 == 1:
                    try:
                        self.store.prune_housekeeping()
                    except Exception:
                        pass
                    if self.twin is not None:
                        try:
                            self.twin.sweep()
                        except Exception:
                            pass
                now = time.time()
                with self._jobs_lock:
                    stuck = [
                        cid
                        for cid, job in list(self._jobs.items())
                        # больше таймаута модели (170 с) плюс описание фото: раньше 90 с убивали живой ответ на холодной модели
                        if now - float(job.get("started") or now) > 240
                    ]
                for cid in stuck:
                    self._cancel_pending(cid)
                    self.store.log_event("warn", "stuck", f"hung generate chat={cid}")
                for update in updates:
                    uid = int(update.get("update_id") or 0)
                    try:
                        _k = next((k for k in update if k != "update_id"), "?")
                        _m = update.get(_k) if isinstance(update.get(_k), dict) else {}
                        _c = (_m.get("chat") or {}).get("id")
                        _t = "sticker" if _m.get("sticker") else ("text" if _m.get("text") else "other")
                        self.store.log_event("info", "raw_update", f"{_k} chat={_c} type={_t} id={uid}")
                    except Exception:
                        pass
                    self.handle_update(update)
                    if uid:
                        offset = uid + 1
                        self.store.set_setting("update_offset", str(offset))
            except TelegramError as exc:
                self.last_error = redact(str(exc))
                body = (exc.description or str(exc)).lower()
                conflict = exc.status == 409 or "conflict" in body
                self.store.log_event("error", "poll", str(exc))
                if conflict:
                    now = time.time()
                    if now - self._last_409 > 600:
                        self._last_409 = now
                        self.notify_owner("Telegram 409: закрой второй START.bat, иначе ответы двоятся.")
                    time.sleep(12)
                    backoff = 12
                    continue
                time.sleep(min(backoff, 30.0))
                backoff = min(backoff * 2, 30.0)
            except Exception as exc:
                self.last_error = redact(str(exc))
                self.store.log_event("error", "poll", str(exc))
                time.sleep(min(backoff, 30.0))
                backoff = min(backoff * 2, 30.0)

    def stop(self) -> None:
        self.running = False

    def snapshot(self) -> dict[str, Any]:
        health = {}
        try:
            health = self.llm.health()
        except Exception as exc:
            health = {"error": redact(str(exc))}
        if isinstance(health, dict) and health.get("error"):
            health["error"] = redact(str(health.get("error")))
        if isinstance(health, dict) and health.get("last_error"):
            health["last_error"] = redact(str(health.get("last_error")))
        conn = self.store.active_connection()
        paused = self.store.paused_chats()
        managed = self.store.managed_chats()
        connected = bool(conn)
        stats = self.store.stats()
        return {
            "ok": True,
            "running": self.running,
            "bot_id": self.bot_id,
            "bot_username": self.bot_username,
            "owner_id": self.commands.owner_id(),
            "uptime_sec": int(time.time() - self.started_at),
            "last_poll_at": self.last_poll_at,
            "last_error": redact(self.last_error),
            "voice_cloud": bool(getattr(self.llm, "voice_cloud", False)),
            "ffmpeg": bool(which_ffmpeg()),
            "last_latency_ms": self.last_latency_ms,
            "model": self.cfg.ollama_model if self.llm.llm_primary != "grok" else (self.cfg.xai_model if self.cfg.xai_api_key else self.cfg.ollama_model),
            "llm_primary": self.llm.llm_primary,
            "llm": health,
            "stats": stats,
            "dry_run": self.dry_run(),
            "global_auto": self.global_auto(),
            "can_connect_to_business": self.can_connect_to_business,
            "account_connection": "CONNECTED" if connected else "DISCONNECTED",
            "business_connection": {
                "ok": connected and connection_can_reply(conn),
                "id": (conn or {}).get("id"),
                "user_id": (conn or {}).get("user_id"),
                "is_enabled": bool((conn or {}).get("is_enabled")),
                "can_reply": bool((conn or {}).get("can_reply")),
            },
            "managed_chats": len(managed),
            "paused_chats": [
                {
                    "chat_id": c.get("chat_id"),
                    "title": c.get("title"),
                    "auto_mode": c.get("auto_mode"),
                    "pause_until": c.get("pause_until"),
                    "remaining_sec": max(0, int(float(c.get("pause_until") or 0) - time.time())),
                }
                for c in paused
            ],
            "drafts_open": len(self.store.recent_drafts(8)),
        }
