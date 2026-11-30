from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from . import ownerkb, policy
from .business import AUTO_MODES
from .config import Config
from .import_tg import import_any, import_stickers
from .storage import Store
from .style import refresh_style_card


HELP_TEXT = (
    "Owner — личный AI-автоответчик Telegram-аккаунта.\n"
    "Люди пишут в обычную личку вам. Бот отвечает от вашего имени через Telegram Business.\n\n"
    "Команды владельца:\n"
    "/status — статус подключения и модели\n"
    "/connect — Telegram Business connection\n"
    "/dryrun on|off — черновики / живые ответы (смотри /status)\n"
    "/auto on|off — глобальный автоответ\n"
    "/chats — управляемые диалоги\n"
    "/pause <chat_id> — пауза диалога\n"
    "/resume <chat_id> — снять паузу\n"
    "/exclude <chat_id> — исключить человека\n"
    "/include <chat_id> — вернуть в AUTO\n"
    "/drafts /last — черновики\n"
    "/mode auto|manual|paused|exclude <chat_id>\n"
    "/clear <chat_id> — память диалога\n"
    "/style — обновить стиль по твоим фразам\n"
    "/import — загрузить экспорт Telegram (папка import)\n"
    "/who girl|guy|gf|dad [chat_id] — пол/тип собеседника\n"
    "/tone soft|street|dry|family [chat_id] — тон диалога\n"
    "/good /bad — этот ответ похож / не похож на тебя\n"
    "/note текст — факт про последнего человека в память\n"
    "/me текст — факты О СЕБЕ (город, работа, дота). /me — показать, /me clear — сброс\n"
    "/voicecloud on|off — слать голосовые в xAI если нет локального Whisper\n"
    "/log on|off|clear — карточки «изменено / удалено» из личек (хранится 14 дней)\n"
    "/dot on|off — команды с точкой в твоих чатах (.coin .dice .rps .ball .love .choose .gpt .bio .name)\n"
    "/facts [вопрос | N | on | off] — личный файл фактов о тебе (только тебе и только здесь); можно просто писать вопрос\n"
    "/memory [chat_id]\n"
    "/model [имя]\n"
    "/provider local|grok — ответы: локальный Qwen или Grok\n"
    "/stats /id /help\n\n"
    "Если вы сами пишете человеку — AI молчит 15 минут в этом чате."
)


class CommandRouter:
    def __init__(
        self,
        cfg: Config,
        store: Store,
        telegram: Any,
        llm: Any,
        get_bot_id: Callable[[], int],
        get_bot_username: Callable[[], str],
        admin_lookup: Callable[[int], list[int]],
        cancel_chat: Callable[[int], None] | None = None,
        cancel_all: Callable[[], None] | None = None,
        twin_store: Any = None,
        twin_runtime: Any = None,
    ):
        self.cfg = cfg
        self.twin_store = twin_store
        self.twin_runtime = twin_runtime
        self.store = store
        self.telegram = telegram
        self.llm = llm
        self.get_bot_id = get_bot_id
        self.get_bot_username = get_bot_username
        self.admin_lookup = admin_lookup
        self.cancel_chat = cancel_chat or (lambda _cid: None)
        self.cancel_all = cancel_all or (lambda: None)
        self.kb_path = Path(cfg.root) / ownerkb.KB_RELATIVE  # the owner's private facts file; tests point it elsewhere

    def owner_id(self) -> int:
        stored = self.store.get_owner_id()
        return stored or int(self.cfg.owner_id or 0)

    def _admins(self, chat_id: int, kind: str) -> list[int]:
        if kind == "private":
            return []
        try:
            return self.admin_lookup(chat_id)
        except Exception:
            return []

    def handle(
        self,
        cmd: str,
        args: str,
        message: dict[str, Any],
        chat: dict[str, Any],
        kind: str,
    ) -> str | None:
        user = message.get("from") or {}
        user_id = int(user.get("id") or 0)
        chat_id = int(chat.get("id") or 0)
        owner = self.owner_id()
        admins = self._admins(chat_id, kind)
        privileged = policy.is_privileged(user_id, owner, admins)
        is_owner = policy.is_owner(user_id, owner)

        if cmd == "start":
            if owner and not is_owner:
                return "Это служебный бот. Пишите человеку в обычную личку."
            return self._start(user_id, user, kind)
        if kind == "private" and owner and not is_owner:
            return "Это служебный бот. Пишите человеку в обычную личку."
        if owner and not is_owner:
            return None  # a group admin used to be able to steer the bot there; now only the owner steers anything
        if cmd == "help":
            return HELP_TEXT
        if cmd == "id":
            return (
                f"chat_id: {chat_id}\n"
                f"user_id: {user_id}\n"
                f"username: @{user.get('username') or '—'}\n"
                f"type: {kind}"
            )
        if cmd == "status":
            return self._status(chat_id, kind)
        if cmd == "twin":
            if not is_owner:
                return "Команда только для владельца."
            if self.twin_store is None:
                return "Digital Twin не подключён к этому запуску."
            from .twin import panel
            parts = (args or "").strip().split(None, 1)
            sub = parts[0].lower() if parts else "status"
            rest = parts[1] if len(parts) > 1 else ""
            extra = self._twin_extra()
            if sub == "rebuild":
                from .twin.build import build_all
                r = build_all(
                    self.cfg.root, self.twin_store, owner_id=self.owner_id(),
                    owner_names=list(self.cfg.bot_names or []) + ["a u g u s t"],
                    data_dir=self.cfg.root / "data", min_contact_msgs=30, max_contacts=40,
                )
                gp = r.get("global_profile") or {}
                return (
                    f"Twin dataset пересобран из {r.get('source')}\n"
                    f"диалогов {r.get('dialogs')}, сэмплов {r.get('samples')}, "
                    f"профилей {r.get('contact_profiles')}\n"
                    f"мед. длина {gp.get('median_len')}, мат {gp.get('profanity_rate')}, "
                    f"пачки {gp.get('burst_share')}\n"
                    "Перезапусти бота, чтобы Twin подхватил новые артефакты."
                )
            return panel.render(self.twin_store, sub, rest, extra=extra)
        if cmd == "memory":
            target = self._parse_chat_id(args, chat_id)
            n = self.store.memory_count(target)
            return f"В памяти чата {target}: {n} реплик (лимит {self.cfg.memory_limit})."
        if cmd == "mode":
            return self._mode(args, chat_id, kind, privileged, is_owner)
        if cmd == "clear":
            target = self._parse_chat_id(args, chat_id)
            if kind != "private" and not privileged and target == chat_id:
                return "Очищать память могут только администраторы группы и владелец."
            if target != chat_id and not is_owner:
                return "Чужой чат может чистить только владелец."
            n = self.store.clear_memory(target)
            return f"Память чата {target} очищена ({n} записей)."
        if cmd == "persona":
            if not is_owner:
                return "Менять общий промпт может только владелец."
            if not args:
                self.store.set_persona(chat_id, None)
                return "Персона чата сброшена к системной."
            self.store.set_persona(chat_id, args)
            return "Персона чата обновлена."
        if cmd == "stats":
            if not is_owner:
                return "Команда только для владельца."
            return self._stats()
        if cmd == "model":
            if not is_owner:
                return "Команда только для владельца."
            if not args:
                return f"Текущая модель Ollama: {self.cfg.ollama_model}"
            self.cfg.ollama_model = args.strip()
            self.llm.ollama_model = self.cfg.ollama_model
            self.store.set_setting("ollama_model", self.cfg.ollama_model)
            return f"Модель Ollama: {self.cfg.ollama_model}"
        if cmd == "provider":
            if not is_owner:
                return "Команда только для владельца."
            arg = (args or "").strip().lower()
            current = getattr(self.llm, "llm_primary", None) or self.cfg.llm_primary
            if not arg:
                return (
                    f"Сейчас: {current}. Локальный Qwen работает без подписки Grok.\n"
                    "/provider local — только ноут (рекомендую)\n"
                    "/provider grok — сначала облако, пока подписка жива"
                )
            if arg in {"auto", "ollama", "qwen", "local"}:
                arg = "local"
            if arg not in {"local", "grok"}:
                return "Нужно: /provider local или /provider grok"
            self.cfg.llm_primary = arg
            self.llm.llm_primary = arg
            self.store.set_setting("llm_primary", arg)
            if arg == "local":
                return "Ок, ответы идут с ноута (Ollama/Qwen). Grok только если локальный ляжет."
            return "Ок, сначала Grok. Если ключ умрёт — сам переключится на Qwen, не будет висеть 90 секунд на 401."
        if cmd == "setowner":
            if owner and not is_owner:
                return "Команда только для владельца."
            target = args.strip()
            if not target:
                return f"Текущий владелец: {owner or 'не задан'}. Передайте user_id."
            try:
                new_id = int(target)
            except ValueError:
                return "Нужен числовой user_id. Напишите /id."
            self.store.set_owner_id(new_id)
            self.cfg.owner_id = new_id
            return f"Владелец установлен: {new_id}"
        if cmd == "style":
            if not is_owner:
                return "Команда только для владельца."
            card = refresh_style_card(self.store, owner)
            n = self.store.get_setting("style_samples") or "0"
            return f"Стиль обновлён по {n} фразам.\n\n{card[:1800]}"
        if cmd == "import":
            if not is_owner:
                return "Команда только для владельца."
            folder = Path(args.strip()) if args.strip() else (self.cfg.root / "import")
            extra = list(self.cfg.bot_names or [])
            extra.append("Owner")
            stats = import_any(self.store, folder, owner, extra)
            if not stats.get("file"):
                return (
                    "Не нашёл экспорт.\n"
                    "Скопируй папку chats из DataExport в import "
                    "(C:\\Users\\User\\Desktop\\Новая папка\\import\\chats) и напиши /import."
                )
            stick = import_stickers(self.store, folder, self.telegram, owner)
            card = refresh_style_card(self.store, owner)
            extra_line = ""
            if stick.get("added"):
                extra_line = f"\nСтикеры: залито {stick['added']} шт, дальше могу кидать как ты."
            elif stick.get("file"):
                extra_line = "\nСтикеры в экспорте нашёл, но Telegram не принял загрузку. Живые стикеры от тебя всё равно запомнятся."
            return (
                f"Импорт: {stats['added']} твоих фраз из {stats['file']} файлов. "
                f"Память по людям: {stats.get('contacts') or 0} чатов. "
                f"Стиль обновлён.{extra_line}\n\n{card[:1000]}"
            )
        if cmd == "who":
            if not is_owner:
                return "Команда только для владельца."
            return self._who(args, chat_id)
        if cmd == "tone":
            if not is_owner:
                return "Команда только для владельца."
            return self._tone(args, chat_id)
        if cmd == "note":
            if not is_owner:
                return "Команда только для владельца."
            return self._note(args, chat_id)
        if cmd == "me":
            if not is_owner:
                return "Команда только для владельца."
            raw = (args or "").strip()
            if not raw:
                cur = (self.store.get_setting("owner_facts") or "").strip()
                return "Факты обо мне:\n" + (cur or "пусто. /me set текст — заменить, /me текст — дописать.")
            if raw.lower() in {"clear", "сброс", "reset"}:
                self.store.set_setting("owner_facts", "")
                return "Факты обо мне очищены."
            if raw.lower().startswith("set ") or raw.startswith("="):
                blob = raw[4:].strip() if raw.lower().startswith("set ") else raw[1:].strip()
                self.store.set_setting("owner_facts", blob[:2000])
                return "Заменил факты про тебя:\n" + blob[:2000]
            prev = (self.store.get_setting("owner_facts") or "").strip()
            blob = (prev + "\n" + raw).strip() if prev else raw
            self.store.set_setting("owner_facts", blob[:2000])
            return "Дописал про тебя:\n" + blob[:2000]
        if cmd == "good":
            if not is_owner:
                return "Команда только для владельца."
            return self._rate(args, chat_id, good=True)
        if cmd == "bad":
            if not is_owner:
                return "Команда только для владельца."
            return self._rate(args, chat_id, good=False)
        if cmd == "voicecloud":
            if not is_owner:
                return "Команда только для владельца."
            return self._voice_cloud(args)
        if cmd == "log":
            if not is_owner:
                return "Команда только для владельца."
            return self._msg_log(args)
        if cmd == "dot":
            if not is_owner:
                return "Команда только для владельца."
            return self._dot_cmds(args)
        if cmd == "facts":
            if not is_owner:
                return "Команда только для владельца."
            if kind != "private":
                return "Факты показываю только в личке с ботом."
            return self._facts(args)
        if cmd in {"dryrun", "live", "auto", "connect", "chats", "drafts", "last", "pause", "resume", "exclude", "include"}:
            if not is_owner:
                return "Команда только для владельца."
            if cmd == "dryrun":
                return self._toggle_flag(args, "dry_run", "DRY RUN")
            if cmd == "live":
                self.store.set_bool("dry_run", False)
                self.cfg.dry_run = False
                return "LIVE: ответы будут уходить собеседникам через ваш аккаунт."
            if cmd == "auto":
                out = self._toggle_flag(args, "global_auto", "Автоответ")
                if args.strip().lower() in {"off", "0", "false", "no"}:
                    self.cancel_all()
                return out
            if cmd == "connect":
                return self._connect()
            if cmd == "chats":
                return self._chats()
            if cmd in {"drafts", "last"}:
                return self._drafts(1 if cmd == "last" else 8)
            if cmd == "pause":
                out = self._set_chat_mode(args, "paused")
                try:
                    self.cancel_chat(int((args or "").strip().split()[0]))
                except (ValueError, IndexError):
                    pass
                return out
            if cmd == "resume":
                return self._set_chat_mode(args, "auto")
            if cmd == "exclude":
                out = self._set_chat_mode(args, "exclude")
                try:
                    self.cancel_chat(int((args or "").strip().split()[0]))
                except (ValueError, IndexError):
                    pass
                return out
            if cmd == "include":
                return self._set_chat_mode(args, "auto")
        return None

    def _parse_chat_id(self, args: str, fallback: int) -> int:
        raw = (args or "").strip().split()
        if not raw:
            return fallback
        try:
            return int(raw[0])
        except ValueError:
            return fallback

    def _toggle_flag(self, args: str, key: str, label: str) -> str:
        wanted = args.strip().lower()
        if wanted in {"on", "1", "true", "yes"}:
            self.store.set_bool(key, True)
            if key == "dry_run":
                self.cfg.dry_run = True
            return f"{label}: ON"
        if wanted in {"off", "0", "false", "no"}:
            self.store.set_bool(key, False)
            if key == "dry_run":
                self.cfg.dry_run = False
            return f"{label}: OFF"
        current = self.store.get_bool(key, True)
        return f"{label} сейчас {'ON' if current else 'OFF'}. /{key.replace('_', '')} on|off"

    def _connect(self) -> str:
        conns = self.store.list_connections()
        lines = [
            f"@YourAutoReplyBot id={self.get_bot_id()}",
            f"can_connect_to_business: {self.store.get_setting('can_connect_to_business') or 'unknown'}",
        ]
        if not conns:
            lines.append("Business connection: DISCONNECTED")
            lines.append(
                "Включите Business Mode в BotFather, затем Настройки → Telegram Business → Чат-боты → @YourAutoReplyBot."
            )
            return "\n".join(lines)
        for conn in conns:
            state = "ON" if conn.get("is_enabled") else "OFF"
            lines.append(
                f"id={conn.get('id')} user={conn.get('user_id')} enabled={state} can_reply={conn.get('can_reply')}"
            )
        return "\n".join(lines)

    def _chats(self) -> str:
        chats = self.store.list_chats(30)
        if not chats:
            return "Управляемых чатов пока нет."
        lines = []
        for chat in chats:
            lines.append(
                f"{chat.get('chat_id')} · {chat.get('title') or '—'} · "
                f"{chat.get('auto_mode') or 'auto'} · mem={chat.get('memory_count')}"
            )
        return "\n".join(lines)

    def _drafts(self, limit: int = 8) -> str:
        drafts = self.store.recent_drafts(limit)
        if not drafts:
            return "Черновиков нет."
        lines = []
        for item in drafts:
            incoming = (item.get("incoming") or "").replace("\n", " ")[:80]
            draft = (item.get("draft") or "").replace("\n", " ")[:120]
            lines.append(f"#{item.get('id')} {item.get('reason')} chat={item.get('chat_id')}\n> {incoming}\n→ {draft}")
        return "\n\n".join(lines)

    def _who(self, args: str, fallback: int) -> str:
        parts = (args or "").strip().split()
        if not parts:
            return "Пример: /who girl 123456  или  /who gf"
        kind = parts[0].lower()
        target = fallback
        if len(parts) > 1:
            target = self._parse_chat_id(parts[1], fallback)
        mapping = {
            "girl": ("female", "soft", "девушка"),
            "female": ("female", "soft", "девушка"),
            "ж": ("female", "soft", "девушка"),
            "девушка": ("female", "soft", "девушка"),
            "gf": ("female", "close", "близкая"),
            "girlfriend": ("female", "close", "близкая"),
            "близкая": ("female", "close", "близкая"),
            "guy": ("male", "street", "парень"),
            "male": ("male", "street", "парень"),
            "м": ("male", "street", "парень"),
            "парень": ("male", "street", "парень"),
            "dry": ("male", "dry", "сухой"),
            "dad": ("male", "family", "отец"),
            "батя": ("male", "family", "отец"),
            "отец": ("male", "family", "отец"),
            "family": ("male", "family", "отец"),
        }
        if kind not in mapping:
            return "Варианты: girl, gf, guy, dad, dry"
        gender, tone, label = mapping[kind]
        if not self.store.get_chat(target):
            self.store.ensure_chat(target, "private", str(target), "always")
        self.store.set_chat_profile(target, gender=gender, relation=label, tone=tone)
        return f"Чат {target}: {label}, тон {tone}. «бро» {'выключен' if gender == 'female' else 'не обязателен'}."

    def _tone(self, args: str, fallback: int) -> str:
        parts = (args or "").strip().split()
        if not parts:
            return "Пример: /tone soft 123456. Варианты: soft, close, street, dry, family"
        tone = parts[0].lower()
        if tone in {"dad", "батя", "отец"}:
            tone = "family"
        if tone not in {"soft", "close", "street", "dry", "family"}:
            return "Тон: soft | close | street | dry | family"
        target = self._parse_chat_id(parts[1], fallback) if len(parts) > 1 else fallback
        if not self.store.get_chat(target):
            self.store.ensure_chat(target, "private", str(target), "always")
        self.store.set_chat_profile(target, tone=tone)
        return f"Чат {target}: тон {tone}"

    def _note(self, args: str, fallback: int) -> str:
        raw = (args or "").strip()
        if not raw:
            return "Пример: /note она моя девушка, живёт в Екб"
        hint = None
        parts = raw.split(None, 1)
        try:
            hint = int(parts[0])
            fact = parts[1] if len(parts) > 1 else ""
        except ValueError:
            fact = raw
        if not fact:
            return "Напиши факт после /note"
        chat_id, _ = self.store.last_rateable(hint)
        target = int(hint or chat_id or fallback or 0)
        row = self.store.get_chat(target) or {}
        title = str(row.get("title") or target)
        self.store.append_contact_exchange(title, them="(заметка)", me=fact, tg_id=target)
        prev = str(row.get("summary") or "")
        self.store.set_summary(target, (fact + " | " + prev)[:500])
        return f"Запомнил про {title} ({target}): {fact[:180]}"

    def _rate(self, args: str, fallback: int, good: bool) -> str:
        hint = None
        token = (args or "").strip().split()
        if token:
            try:
                hint = int(token[0])
            except ValueError:
                hint = None
        chat_id, last = self.store.last_rateable(hint or None)
        if not last:
            hist = self.store.history(hint or fallback, 8)
            for item in reversed(hist):
                if item.get("role") == "assistant":
                    last = str(item.get("content") or "")
                    chat_id = hint or fallback
                    break
        if not last:
            return "Не вижу последний ответ. Напиши /good или /bad сразу после черновика DRY RUN или живого ответа. Можно /good 123456 с chat_id из /chats."
        target = int(chat_id or fallback or 0)
        if good:
            self.store.add_rating(target, last, "good")
            return f"Ок, запомнил как твой тон (чат {target})."
        self.store.add_rating(target, last, "bad")
        return f"Ок, такой тон больше не усиливаю (чат {target})."

    def _voice_cloud(self, args: str) -> str:
        wanted = (args or "").strip().lower()
        if wanted in {"on", "1", "true", "yes"}:
            self.store.set_bool("voice_cloud", True)
            self.llm.voice_cloud = True
            return (
                "Voice cloud ON. Если локального Whisper нет, ogg уйдёт в xAI "
                "api.x.ai/v1/audio/transcriptions (тот же ключ, что у Grok). Личные войсы покидают компьютер."
            )
        if wanted in {"off", "0", "false", "no"}:
            self.store.set_bool("voice_cloud", False)
            self.llm.voice_cloud = False
            return "Voice cloud OFF. Голосовые только локально. Нет Whisper — бот не будет выдумывать, что там сказано."
        state = "ON" if getattr(self.llm, "voice_cloud", False) else "OFF"
        return f"Voice cloud сейчас {state}. /voicecloud on|off"

    def _dot_cmds(self, args: str) -> str:
        wanted = (args or "").strip().lower()
        if wanted in {"on", "1", "true", "yes"}:
            self.store.set_bool("dot_cmds", True)
            return "Команды с точкой ON (.coin .dice .rps .ball .love .choose .gpt .ping .bio .name). Список: .help в любом личном чате."
        if wanted in {"off", "0", "false", "no"}:
            self.store.set_bool("dot_cmds", False)
            return "Команды с точкой OFF: я не реагирую на твои .команды."
        state = "ON" if self.store.get_bool("dot_cmds", True) else "OFF"
        return f"Команды с точкой: {state}. /dot on|off"

    def facts_reply(self, text: str) -> str | None:
        """Answer a plain-text question from the owner out of the private facts file.
        Only the engine's owner-in-private-chat branch calls this; the file never goes to an LLM or a contact."""
        if not self.store.get_bool("owner_kb", True):
            return None
        question = (text or "").strip()
        if not question:
            return None
        return ownerkb.answer(ownerkb.load(self.kb_path), question)

    def _facts(self, args: str) -> str:
        raw = (args or "").strip()
        low = raw.lower()
        if low in {"on", "1", "true", "yes"}:
            self.store.set_bool("owner_kb", True)
            return "Ответы по файлу фактов ON: пиши мне вопрос обычным текстом, отвечу только тебе и только здесь."
        if low in {"off", "0", "false", "no"}:
            self.store.set_bool("owner_kb", False)
            return "Ответы по файлу фактов OFF: на обычный текст молчу. /facts вопрос по-прежнему работает."
        sections = ownerkb.load(self.kb_path)
        if not raw:
            state = "ON" if self.store.get_bool("owner_kb", True) else "OFF"
            if not sections:
                return "Файл фактов не нашла (private/ФАКТЫ_ОБО_МНЕ.md)."
            return (
                f"Файл фактов о тебе (ответы обычным текстом: {state}). Разделы:\n{ownerkb.outline(sections)}\n\n"
                "/facts 3 — раздел целиком, /facts вопрос — поиск, /facts on|off"
            )
        if raw.isdigit():
            return ownerkb.section_text(sections, int(raw)) or "Такого раздела нет. /facts покажет список."
        return ownerkb.answer(sections, raw)

    def _msg_log(self, args: str) -> str:
        wanted = (args or "").strip().lower()
        if wanted in {"on", "1", "true", "yes"}:
            self.store.set_bool("msg_log", True)
            return "Журнал ON. Покажу, что собеседник изменил или удалил в личках."
        if wanted in {"off", "0", "false", "no"}:
            self.store.set_bool("msg_log", False)
            return "Журнал OFF: новое не запоминаю и карточек не будет. Уже сохранённое сотрёт /log clear."
        if wanted == "clear":
            return f"Стёрла сохранённые сообщения журнала: {self.store.clear_biz_cache()}."
        state = "ON" if self.store.get_bool("msg_log", True) else "OFF"
        return (
            f"Журнал изменённых и удалённых сообщений: {state}. "
            f"В памяти {self.store.count_biz_cache()} сообщений (хранятся 14 дней, только входящие, на этом ПК).\n"
            "/log on|off|clear"
        )

    def _set_chat_mode(self, args: str, auto_mode: str) -> str:
        try:
            target = int((args or "").strip().split()[0])
        except (ValueError, IndexError):
            return "Нужен chat_id. Смотрите /chats."
        row = self.store.get_chat(target)
        if not row:
            self.store.ensure_chat(target, "private", str(target), "always")
        self.store.set_auto_mode(target, auto_mode)
        if auto_mode == "auto":
            self.store.set_pause_until(target, 0)
        return f"Чат {target}: {auto_mode}"

    def _start(self, user_id: int, user: dict[str, Any], kind: str) -> str:
        owner = self.owner_id()
        extra = ""
        if not owner:
            self.store.set_owner_id(user_id)
            self.cfg.owner_id = user_id
            extra = "\nВы назначены владельцем бота."
        name = user.get("first_name") or "друг"
        return (
            f"Привет, {name}. Это панель личного автоответчика, не чат для контактов.\n"
            f"DRY RUN по умолчанию. Живые ответы: /dryrun off\n\n"
            f"{HELP_TEXT}{extra}"
        )

    def _provider_line(self) -> str:
        """Truthful current provider, not the config default."""
        try:
            health = self.llm.health()
        except Exception as exc:  # noqa: BLE001
            return f"провайдер: неизвестно ({str(exc)[:60]})"
        primary = getattr(self.llm, "llm_primary", "local")
        ollama_ok = bool(health.get("ollama_ok"))
        has_grok = bool(getattr(self.llm, "xai_api_key", "")) and getattr(self.llm, "xai_fallback", False)
        if primary == "grok" and has_grok:
            head = f"Grok {getattr(self.llm, 'xai_model', '')}"
            tail = "Ollama резерв" if ollama_ok else "Ollama down"
        elif ollama_ok:
            head = f"Ollama {getattr(self.llm, 'ollama_model', '')}"
            tail = "Grok резерв" if has_grok else "без резерва"
        elif has_grok:
            head = f"Grok {getattr(self.llm, 'xai_model', '')} (Ollama down)"
            tail = "локальная модель недоступна"
        else:
            head = "НЕТ провайдера"
            tail = "Ollama down, ключа Grok нет"
        return f"{head} · {tail}"

    def _twin_extra(self) -> dict[str, Any]:
        rt = self.twin_runtime
        gp = getattr(rt, "global_profile", None)
        return {
            "provider": self._provider_line(),
            "live_send": bool(getattr(rt, "live_send", False)),
            "global_profile_samples": getattr(gp, "samples", 0) if gp else 0,
            "retriever_size": len(getattr(rt, "retriever").examples) if rt and getattr(rt, "retriever", None) else 0,
        }

    def _status(self, chat_id: int, kind: str) -> str:
        chat = self.store.get_chat(chat_id) or {}
        conn = self.store.active_connection()
        dry = self.store.get_bool("dry_run", True)
        auto = self.store.get_bool("global_auto", True)
        lines = [
            f"Бот: @{self.get_bot_username()} — ok",
            f"Провайдер: {self._provider_line()}",
            f"Аккаунт: {'CONNECTED' if conn else 'DISCONNECTED'}",
            f"Business: {'ok' if conn else 'error'}",
            f"Auto-reply (старый): {'ON' if auto else 'OFF'}",
            f"DRY RUN: {'ON' if dry else 'OFF'}",
        ]
        if self.twin_store is not None:
            rt = self.twin_runtime
            paused = self.twin_store.global_pause()
            n_modes = sum(1 for m in self.twin_store.list_modes() if str(m.get("mode")).upper() != "OFF")
            agg = self.twin_store.evaluation_summary()
            sim = f"{agg['OWNER_SIMILARITY_SCORE']:.2f} (n={agg['n']})" if agg else "нет данных"
            lines += [
                f"Digital Twin: подключён · LIVE SEND {'ON' if getattr(rt, 'live_send', False) else 'OFF'}",
                f"GLOBAL PAUSE: {'ON' if paused else 'OFF'} · контактов не-OFF: {n_modes}",
                f"OWNER_SIMILARITY: {sim}",
            ]
        else:
            lines.append("Digital Twin: не подключён")
        lines += [
            f"Чат: {kind} mode={chat.get('auto_mode') or 'auto'}",
            f"Память: {self.store.memory_count(chat_id)}/{self.cfg.memory_limit}",
        ]
        return "\n".join(lines)

    def _stats(self) -> str:
        s = self.store.stats()
        health = {}
        try:
            health = self.llm.health()
        except Exception as exc:
            health = {"error": str(exc)}
        return (
            f"Чатов: {s['chats']}\n"
            f"Сообщений: {s['messages']}\n"
            f"Обработано входящих: {s.get('messages_processed', 0)}\n"
            f"Сгенерировано: {s.get('replies_generated', 0)}\n"
            f"Отправлено: {s.get('replies_sent', 0)}\n"
            f"Needs owner: {s.get('needs_owner', 0)}\n"
            f"Черновиков: {s.get('drafts', 0)}\n"
            f"Ollama: {'ok' if health.get('ollama_ok') else 'down'}\n"
            f"Модель: {self.cfg.ollama_model}\n"
            f"Модели: {', '.join(health.get('models') or []) or '—'}"
        )

    def _mode(self, args: str, chat_id: int, kind: str, privileged: bool, is_owner: bool) -> str:
        parts = args.strip().split()
        if parts and parts[0] in AUTO_MODES and is_owner:
            wanted = parts[0]
            target = chat_id
            if len(parts) > 1:
                try:
                    target = int(parts[1])
                except ValueError:
                    return "Второй аргумент должен быть chat_id."
            if not self.store.get_chat(target):
                self.store.ensure_chat(target, "private", str(target), "always")
            self.store.set_auto_mode(target, wanted)
            if wanted == "auto":
                self.store.set_pause_until(target, 0)
            return f"Чат {target}: {wanted}"
        if kind == "private" and not (parts and parts[0] in policy.GROUP_MODES):
            return "Личный автоответ: /mode auto|manual|paused|exclude <chat_id>"
        if not privileged:
            return "Менять режим могут только администраторы группы и владелец."
        wanted = (parts[0] if parts else "").lower()
        if not wanted:
            chat = self.store.get_chat(chat_id) or {}
            return f"Текущий режим: {chat.get('mode') or self.cfg.default_group_mode}\nДоступно: off, mention, always, smart"
        if wanted not in policy.GROUP_MODES:
            return "Неизвестный режим. Используйте: off, mention, always, smart"
        self.store.set_mode(chat_id, wanted)
        return f"Режим группы: {wanted}"
