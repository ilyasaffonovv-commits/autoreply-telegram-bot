#!/usr/bin/env python3
from __future__ import annotations

import os
import signal
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from autoreply.commands import HELP_TEXT  # noqa: E402
from autoreply.config import load_config  # noqa: E402
from autoreply.engine import BotEngine  # noqa: E402
from autoreply.llm import LLM  # noqa: E402
from autoreply.status_server import TOKEN_HEADER, StatusServer, load_or_create_token  # noqa: E402
from autoreply.storage import Store  # noqa: E402
from autoreply.telegram_api import TelegramAPI  # noqa: E402
from autoreply.lockfile import take_lock  # noqa: E402
from autoreply.rate_limit import RateLimiter  # noqa: E402


COMMANDS = [
    {"command": "start", "description": "Панель личного автоответчика"},
    {"command": "help", "description": "Справка"},
    {"command": "status", "description": "Статус бота, Ollama и Business"},
    {"command": "connect", "description": "Состояние Telegram Business"},
    {"command": "dryrun", "description": "DRY RUN on|off"},
    {"command": "auto", "description": "Глобальный автоответ on|off"},
    {"command": "chats", "description": "Управляемые диалоги"},
    {"command": "pause", "description": "Пауза диалога: /pause chat_id"},
    {"command": "resume", "description": "Снять паузу: /resume chat_id"},
    {"command": "drafts", "description": "Черновики DRY RUN / NEEDS_OWNER"},
    {"command": "last", "description": "Последний черновик"},
    {"command": "style", "description": "Обновить стиль по твоим фразам"},
    {"command": "import", "description": "Импорт экспорта Telegram"},
    {"command": "who", "description": "Пол собеседника: /who girl|guy|gf"},
    {"command": "tone", "description": "Тон чата: /tone soft|street|dry"},
    {"command": "note", "description": "Факт про человека: /note текст"},
    {"command": "me", "description": "Факты о себе: /me город ..."},
    {"command": "good", "description": "Последний черновик похож на тебя"},
    {"command": "bad", "description": "Последний черновик не похож на тебя"},
    {"command": "clear", "description": "Память диалога: /clear chat_id"},
    {"command": "voicecloud", "description": "Голос в xAI: on|off (по умолчанию off)"},
    {"command": "log", "description": "Карточки изменённых/удалённых: on|off|clear"},
    {"command": "dot", "description": "Команды с точкой в твоих чатах: on|off"},
    {"command": "facts", "description": "Факты о тебе: спроси словами (только тебе)"},
    {"command": "model", "description": "Модель Ollama: /model qwen3.5:4b"},
    {"command": "provider", "description": "Откуда ответы: local (Qwen) или grok"},
    {"command": "id", "description": "ID чата и пользователя"},
    {"command": "twin", "description": "Digital Twin: status|pause|contacts|modes|shadow|quality"},
]


def build_twin(cfg, store):
    """Best-effort Digital Twin runtime. Never blocks bot startup on failure."""
    try:
        from autoreply.twin.store import TwinStore
        from autoreply.twin.runtime import TwinRuntime
        from autoreply.twin.build import load_global_profile, load_retriever

        tstore = TwinStore(cfg.database_path)
        gp = load_global_profile(tstore)
        retr = load_retriever(cfg.root / "data")
        owner_facts = store.get_setting("owner_facts") or ""
        rt = TwinRuntime(
            tstore,
            None,  # llm injected by caller
            global_profile=gp,
            retriever=retr,
            owner_facts=owner_facts,
            logger=store.log_event,
        )
        return rt, tstore, gp
    except Exception as exc:  # noqa: BLE001
        print(f"Digital Twin не поднялся: {exc}")
        return None, None, None


def main() -> int:
    cfg = load_config(ROOT)
    if not cfg.telegram_token:
        print("Нет токена. Заполните telegram_token в config.json или TELEGRAM_TOKEN.")
        return 2

    db = cfg.database_path
    if db.exists():
        try:
            import sqlite3

            con = sqlite3.connect(str(db))
            ok = con.execute("PRAGMA integrity_check").fetchone()
            con.close()
            if not ok or str(ok[0]) != "ok":
                print("SQLite повреждена:", ok)
                print("Восстанови data\\autoreply.db из бэкапа.")
                return 3
        except Exception as exc:
            print("SQLite не открылась:", exc)
            return 3

    store = Store(cfg.database_path)
    try:
        store.prune_housekeeping()
    except Exception:
        pass
    store.set_bool("dry_run", store.get_bool("dry_run", cfg.dry_run))
    limiter = RateLimiter(cfg.per_chat_min_interval, cfg.global_per_sec)
    telegram = TelegramAPI(cfg.telegram_token, limiter=limiter)
    llm = LLM(
        ollama_url=cfg.ollama_url,
        ollama_model=cfg.ollama_model,
        timeout=cfg.ollama_timeout_sec,
        xai_fallback=cfg.xai_fallback,
        xai_url=cfg.xai_url,
        xai_model=cfg.xai_model,
        xai_api_key=cfg.xai_api_key,
        voice_cloud=cfg.voice_cloud,
        llm_primary=cfg.llm_primary,
    )
    twin_rt, twin_store, twin_gp = build_twin(cfg, store)
    if twin_rt is not None:
        twin_rt.llm = llm
        print(
            f"Digital Twin: ON. global profile {'загружен' if twin_gp and twin_gp.samples else 'пустой'}"
            f", примеров для retrieval: {len(twin_rt.retriever.examples)}"
        )
    engine = BotEngine(cfg, store, telegram, llm, twin=twin_rt)
    if store.get_setting("voice_cloud") is not None:
        llm.voice_cloud = store.get_bool("voice_cloud", False)

    print("Проверка Telegram getMe…")
    me = engine.identify()
    username = str(me.get("username") or "")
    print(f"Бот: @{username} id={me.get('id')} name={me.get('first_name')}")
    print(f"can_connect_to_business: {me.get('can_connect_to_business')}")
    try:
        hook = telegram.get_webhook_info()
        url = str(hook.get("url") or "")
        print("webhook:", "empty (long poll OK)" if not url else "SET — снимаю webhook для long poll")
        if url:
            try:
                telegram.call("deleteWebhook", {"drop_pending_updates": False})
                print("webhook cleared")
            except Exception as exc:
                print("deleteWebhook:", type(exc).__name__)
    except Exception as exc:
        print("webhook info:", type(exc).__name__)
    if username.lower() != cfg.bot_username.lower():
        print(f"Внимание: ожидался @{cfg.bot_username}, получен @{username}")

    try:
        telegram.set_my_commands(COMMANDS)
        print("Команды Telegram установлены.")
    except Exception as exc:
        print(f"Не удалось setMyCommands: {exc}")

    health = llm.health()
    # Auto: if the local model is down but a Grok key exists, make Grok the
    # effective primary for this run so replies don't hang on every Ollama miss.
    if not health.get("ollama_ok") and cfg.xai_api_key and llm.llm_primary != "grok":
        if not store.get_setting("llm_primary"):  # user never pinned a choice
            llm.llm_primary = "grok"
            engine.cfg.llm_primary = "grok"
            print("Ollama недоступна → primary переключён на Grok на этот запуск (/provider local вернёт локальный).")
    primary = llm.llm_primary
    if primary == "grok" and cfg.xai_api_key:
        print(f"Ответы: сначала {cfg.xai_model} (Grok), запасной Ollama.")
    else:
        print("Ответы: локальный Ollama/Qwen. Grok запасной, без подписки не нужен.")
        print("Переключить: /provider grok   или   /provider local")
    if health.get("ollama_ok"):
        print(f"Ollama OK. Модель: {engine.cfg.ollama_model}. Доступны: {', '.join(health.get('models') or []) or '—'}")
        threading.Thread(target=llm.warmup, daemon=True).start()
        print("Ollama: грею модель в фоне, первый ответ не должен тупить.")
    else:
        print(f"Ollama недоступна ({health.get('ollama_error') or 'нет связи'}).")
        if not cfg.xai_api_key:
            print("Ответы появятся после запуска Ollama с моделью Qwen или ключа Grok.")

    status = StatusServer(
        cfg.status_host, cfg.status_port, engine, store,
        token=load_or_create_token(cfg.root / "data" / "status.token"),
    )
    try:
        status.start()
        print(f"Status API: http://{cfg.status_host}:{cfg.status_port}/status (нужен заголовок {TOKEN_HEADER}, ключ в data/status.token)")
    except OSError as exc:
        print(f"Status API не запущен: {exc}")

    store.log_event("info", "boot", f"started @{engine.bot_username} dry_run={int(engine.dry_run())}")
    from autoreply.media import has_local_stt, which_ffmpeg

    print("SQLite:", cfg.database_path, "exists" if cfg.database_path.exists() else "NEW")
    print("ffmpeg:", "OK" if which_ffmpeg() else "MISSING (видео по заставке)")
    print("Local STT:", "OK" if has_local_stt() else "MISSING (войсы не в облако)")
    print("Long polling. Ctrl+C для остановки.")
    print("Режим:", "DRY RUN" if engine.dry_run() else "LIVE")
    print(
        "Голосовые: только локальный Whisper"
        if not llm.voice_cloud
        else "Голосовые: local Whisper, иначе xAI (облако)"
    )
    print(HELP_TEXT.split("\n\n")[0])

    if engine.commands.owner_id():
        if primary == "grok" and cfg.xai_api_key:
            model_line = f"{cfg.xai_model} (Grok, облако), запасной Ollama"
        elif cfg.xai_api_key:
            model_line = f"{engine.cfg.ollama_model} (локально), Grok запасной"
        else:
            model_line = f"{engine.cfg.ollama_model} (локально)"
        hint = (
            "Owner Personal Auto-Reply запущен.\n"
            f"DRY RUN: {'ON' if engine.dry_run() else 'OFF'}\n"
            f"Модель: {model_line}\n"
            f"Business Mode в BotFather: {'ON' if engine.can_connect_to_business else 'OFF'}\n"
        )
        if not engine.can_connect_to_business:
            hint += (
                "\nОдно действие: @BotFather → /mybots → YourAutoReplyBot → Bot Settings → Business Mode → ON.\n"
                "Затем Telegram → Настройки → Telegram Business → Чат-боты → @YourAutoReplyBot (право Reply)."
            )
        elif not store.active_connection():
            hint += "\nПодключите бота в Настройки → Telegram Business → Чат-боты."
        try:
            telegram.send_message(engine.commands.owner_id(), hint)
        except Exception as exc:
            print(f"Не удалось написать владельцу: {exc}")

    lock = ROOT / "bot.lock"
    lock_state = take_lock(lock)
    if lock_state == "busy":
        print("WARN: bot.lock — другой процесс жив. Закрой старый START.bat или будет Telegram 409.")
        print("[ERROR] already running")
        return 4
    elif lock_state == "stale_cleared":
        print("старый bot.lock снят (процесс уже не жив).")

    def handle_stop(_sig=None, _frm=None):
        engine.stop()

    signal.signal(signal.SIGINT, handle_stop)
    signal.signal(signal.SIGTERM, handle_stop)

    try:
        engine.poll_forever()
    except KeyboardInterrupt:
        engine.stop()
    finally:
        try:
            lock.unlink(missing_ok=True)
        except Exception:
            pass
        status.stop()
        store.log_event("info", "boot", "stopped")
        if twin_store is not None:
            try:
                twin_store.close()
            except Exception:
                pass
        store.close()
        time.sleep(0.05)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
