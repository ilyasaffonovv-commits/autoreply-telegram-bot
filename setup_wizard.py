"""First-run setup wizard for the autoreply bot. Standard library only.

START.bat runs it automatically when config.json is missing. It asks a few questions,
checks the token and writes config.json. Run it again with --reset to change the answers.

Flags: --reset  --lang ru|en
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "config.json"
EXAMPLE = ROOT / "config.example.json"

T = {
    "ru": {
        "title": "Автоответчик: первая настройка",
        "have": "config.json уже есть и заполнен. Чтобы задать заново: START.bat --reset",
        "token_q": "Токен бота (создай нового у @BotFather: /newbot). Вставь и нажми Enter",
        "token_fmt": "Токен выглядит странно. Он такой: 123456789:AA... Попробуй ещё раз.",
        "token_bad": "Telegram не принял токен. Проверь, что скопировал целиком.",
        "token_ok": "Бот найден: @{u}",
        "token_offline": "Не смог проверить токен (нет связи с Telegram). Продолжаю, проверь потом.",
        "owner_q": "Твой Telegram id (число). Узнать: напиши боту @userinfobot. Вставь и нажми Enter",
        "owner_bad": "Нужно только число, например 123456789.",
        "brain_q": "Чем отвечать?  1 = Ollama (бесплатно, локально)  2 = Grok (платно, умнее)  [1/2]",
        "grok_q": "Ключ xAI (Grok). Вставь и нажми Enter",
        "grok_empty": "Пустой ключ. Беру Ollama.",
        "model_q": "Модель Ollama (Enter = {m})",
        "ollama_down": "Ollama не запущена или не стоит. Скачай с ollama.com. Без неё и без Grok бот отвечать не сможет.",
        "model_missing": "Модель {m} ещё не скачана. Скачай: ollama pull {m}",
        "model_pull": "Скачать сейчас? [Y/n]",
        "saved": "Готово: настройки в config.json. Бот стартует в безопасном режиме (dry_run): ответы приходят тебе черновиками.",
        "next": "Дальше: Telegram -> Настройки -> Telegram Business -> Чат-боты -> выбери своего бота.",
    },
    "en": {
        "title": "Autoreply bot: first-time setup",
        "have": "config.json already exists and is filled in. To redo it: START.bat --reset",
        "token_q": "Bot token (create a new bot with @BotFather: /newbot). Paste it and press Enter",
        "token_fmt": "That token looks wrong. It looks like 123456789:AA... Try again.",
        "token_bad": "Telegram did not accept this token. Check that you copied all of it.",
        "token_ok": "Bot found: @{u}",
        "token_offline": "Could not check the token (no connection to Telegram). Continuing, check it later.",
        "owner_q": "Your Telegram id (a number). Find it by messaging @userinfobot. Paste it and press Enter",
        "owner_bad": "Digits only, for example 123456789.",
        "brain_q": "What should write the replies?  1 = Ollama (free, local)  2 = Grok (paid, smarter)  [1/2]",
        "grok_q": "xAI (Grok) API key. Paste it and press Enter",
        "grok_empty": "Empty key. Using Ollama.",
        "model_q": "Ollama model (Enter = {m})",
        "ollama_down": "Ollama is not running or not installed. Get it at ollama.com. Without it and without Grok the bot cannot reply.",
        "model_missing": "Model {m} is not downloaded yet. Download it: ollama pull {m}",
        "model_pull": "Download it now? [Y/n]",
        "saved": "Done: settings saved to config.json. The bot starts in safe mode (dry_run): replies arrive to you as drafts.",
        "next": "Next: Telegram -> Settings -> Telegram Business -> Chatbots -> pick your bot.",
    },
}
L = T["en"]


def say(key: str, **kw) -> None:
    print(L[key].format(**kw))


def ask(key: str, default: str = "", **kw) -> str:
    try:
        return input(L[key].format(**kw) + ": ").strip() or default
    except EOFError:
        sys.exit(1)


def yes(key: str) -> bool:
    try:
        a = input(L[key] + " ").strip().lower()
    except EOFError:
        sys.exit(1)
    return not a or a[0] in "yд1"


def pick_language(argv: list[str]) -> str:
    if "--lang" in argv:
        i = argv.index("--lang")
        if i + 1 < len(argv) and argv[i + 1] in T:
            return argv[i + 1]
    try:
        a = input("Language / Язык:  1 = English,  2 = Русский  [1/2]: ").strip()
    except EOFError:
        sys.exit(1)
    return "ru" if a == "2" else "en"


def check_token(token: str) -> tuple[str, str]:
    if os.environ.get("WIZARD_NO_NET"):
        return ("offline", "")
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/getMe", timeout=10) as r:
            data = json.load(r)
        return ("ok", data["result"].get("username", "")) if data.get("ok") else ("bad", "")
    except urllib.error.HTTPError as e:
        return ("bad", "") if e.code in (401, 404) else ("offline", "")
    except Exception:
        return ("offline", "")


def ollama_models(url: str) -> list[str] | None:
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/api/tags", timeout=4) as r:
            return [m["name"] for m in json.load(r).get("models", [])]
    except Exception:
        return None


def configured() -> bool:
    try:
        c = json.loads(CONFIG.read_text(encoding="utf-8"))
    except Exception:
        return False
    tok = str(c.get("telegram_token", ""))
    return bool(re.fullmatch(r"\d{6,}:[A-Za-z0-9_-]{20,}", tok)) and int(c.get("owner_id") or 0) > 0


def main(argv: list[str]) -> int:
    global L
    os.chdir(ROOT)
    if configured() and "--reset" not in argv:
        return 0
    L = T[pick_language(argv)]
    print("\n=== " + L["title"] + " ===\n")
    cfg = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    username = ""
    while True:
        token = ask("token_q")
        if not re.fullmatch(r"\d{6,}:[A-Za-z0-9_-]{20,}", token):
            say("token_fmt")
            continue
        status, username = check_token(token)
        if status == "bad":
            say("token_bad")
            continue
        say("token_ok", u=username) if status == "ok" else say("token_offline")
        cfg["telegram_token"] = token
        if username:
            cfg["bot_username"] = username
        break
    while True:
        owner = ask("owner_q")
        if owner.isdigit() and int(owner) > 0:
            cfg["owner_id"] = int(owner)
            break
        say("owner_bad")

    if ask("brain_q", "1") == "2":
        key = ask("grok_q")
        if key:
            cfg["xai_api_key"] = key
            cfg["llm_primary"] = "grok"
        else:
            say("grok_empty")
    if cfg.get("llm_primary") != "grok":
        cfg["llm_primary"] = "local"
        model = ask("model_q", cfg["ollama_model"], m=cfg["ollama_model"])
        cfg["ollama_model"] = model
        have = ollama_models(cfg["ollama_url"])
        if have is None:
            say("ollama_down")
        elif model not in have:
            say("model_missing", m=model)
            if shutil.which("ollama") and yes("model_pull"):
                subprocess.call(["ollama", "pull", model])

    cfg["dry_run"] = True
    CONFIG.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    say("saved")
    say("next")
    print()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(1)
