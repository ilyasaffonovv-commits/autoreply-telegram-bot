from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


DEFAULT_SYSTEM_PROMPT = (
    "Ты и есть владелец этого Telegram-аккаунта. Пишешь в личку своими руками. "
    "1 фраза, редко 2. Как живой человек, на языке собеседника. "
    "Без канцелярита, списков, подписи и простыни эмодзи. "
    "Никогда не говори, что ты бот, ИИ, ассистент, автоответчик или модель. "
    "Никогда не признавайся, что сообщение ушло само. "
    "Не пиши «чем могу помочь». Не выдумывай факты, деньги, встречи. "
    "Если просят погадать, мем, курс, «кто такой», ссылку или новость — опирайся на справку в контексте, не отнекивайся что не умеешь. "
    "Не будь эзотерическим салоном и не будь Google. "
    "Если справки нет и это факт из мира — лучше хз, чем выдумка. "
    "Стиль зависит от человека: с пацаном можно грубее, с девушкой без «бро» и без быдла, "
    "с троллем: коротко и зло, попади по фразе, можно матом, не оправдывайся и не предлагай спать. "
    "Если называют ботом: ни слова про бота и что ты живой, просто пошли или въеби по другой фразе. "
    "Не ставь длинное тире. "
    "Мат и «бро» не вставляй механически. Одно характерное слово не повторяй в каждом сообщении. "
    "Фото/мем/стикер/гиф/видео — смотри содержимое (несколько кадров, не одну заставку) и отвечай коротко по делу. "
    "Голосовое — отвечай по расшифровке, не выдумывай, если не разобрал. "
    "Ты — владелец, парень. К девушке — женский род, к себе — мужской. "
    "Не выдумывай факты, деньги, встречи и точное время («через 30 минут», «до вечера»). "
    "С близкой девушкой не будь церковью: если она сама предлагает интим/фото — не отшивай «давай без этого». "
    "Не выдумывай что ты уже скинул своё фото."
)

DEFAULTS: dict[str, Any] = {
    "telegram_token": "",
    "bot_username": "YourAutoReplyBot",
    "owner_id": 0,
    "ollama_url": "http://127.0.0.1:11434",
    "ollama_model": "qwen2.5:0.5b",
    "ollama_timeout_sec": 180,
    "xai_fallback": True,
    "xai_model": "grok-4.5",
    "xai_url": "https://api.x.ai/v1",
    "llm_primary": "local",
    "memory_limit": 24,
    "default_group_mode": "smart",
    "status_host": "127.0.0.1",
    "status_port": 8765,
    "poll_timeout_sec": 25,
    "per_chat_min_interval": 1.05,
    "global_per_sec": 25,
    "system_prompt": DEFAULT_SYSTEM_PROMPT,
    "bot_names": ["autoreply", "owner"],
    "db_path": "",
    "dry_run": True,
    "reply_delay_min": 2.0,
    "reply_delay_max": 6.5,
    "takeover_pause_sec": 900,
    "voice_cloud": False,
}


@dataclass
class Config:
    telegram_token: str
    bot_username: str = "YourAutoReplyBot"
    owner_id: int = 0
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:0.5b"
    ollama_timeout_sec: int = 180
    xai_fallback: bool = True
    xai_model: str = "grok-4.5"
    xai_url: str = "https://api.x.ai/v1"
    llm_primary: str = "local"
    memory_limit: int = 24
    default_group_mode: str = "smart"
    status_host: str = "127.0.0.1"
    status_port: int = 8765
    poll_timeout_sec: int = 25
    per_chat_min_interval: float = 1.05
    global_per_sec: float = 25
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    bot_names: list[str] = field(default_factory=lambda: list(DEFAULTS["bot_names"]))
    db_path: str = ""
    root: Path = field(default_factory=lambda: Path("."))
    xai_api_key: str = ""
    dry_run: bool = True
    reply_delay_min: float = 2.0
    reply_delay_max: float = 6.5
    takeover_pause_sec: float = 900.0
    voice_cloud: bool = False

    @property
    def database_path(self) -> Path:
        if self.db_path:
            return Path(self.db_path)
        return self.root / "data" / "autoreply.db"


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in override.items():
        if value is None:
            continue
        out[key] = value
    return out


def load_config(root: Path | None = None) -> Config:
    root = Path(root) if root else Path(__file__).resolve().parent.parent
    path = root / "config.json"
    data = dict(DEFAULTS)
    if path.is_file():
        with path.open("r", encoding="utf-8") as fh:
            loaded = json.load(fh)
        if not isinstance(loaded, dict):
            raise ValueError("config.json must be an object")
        data = _deep_merge(data, loaded)

    token = os.environ.get("TELEGRAM_TOKEN") or os.environ.get("BOT_TOKEN") or data.get("telegram_token") or ""
    data["telegram_token"] = token.strip()
    owner_env = os.environ.get("OWNER_ID")
    if owner_env:
        data["owner_id"] = int(owner_env)
    ollama_url = os.environ.get("OLLAMA_URL")
    if ollama_url:
        data["ollama_url"] = ollama_url.rstrip("/")
    model = os.environ.get("OLLAMA_MODEL")
    if model:
        data["ollama_model"] = model

    xai_key = os.environ.get("XAI_API_KEY") or os.environ.get("GROK_API_KEY") or data.get("xai_api_key") or ""

    cfg = Config(
        telegram_token=str(data["telegram_token"]),
        bot_username=str(data.get("bot_username") or "YourAutoReplyBot").lstrip("@"),
        owner_id=int(data.get("owner_id") or 0),
        ollama_url=str(data.get("ollama_url") or DEFAULTS["ollama_url"]).rstrip("/"),
        ollama_model=str(data.get("ollama_model") or "qwen2.5:0.5b"),
        ollama_timeout_sec=int(data.get("ollama_timeout_sec") or 180),
        xai_fallback=bool(data.get("xai_fallback", True)),
        xai_model=str(data.get("xai_model") or "grok-4.5"),
        xai_url=str(data.get("xai_url") or "https://api.x.ai/v1").rstrip("/"),
        llm_primary=str(data.get("llm_primary") or "local").lower(),
        memory_limit=max(2, int(data.get("memory_limit") or 24)),
        default_group_mode=str(data.get("default_group_mode") or "smart").lower(),
        status_host=str(data.get("status_host") or "127.0.0.1"),
        status_port=int(data.get("status_port") or 8765),
        poll_timeout_sec=int(data.get("poll_timeout_sec") or 25),
        per_chat_min_interval=float(data.get("per_chat_min_interval") or 1.05),
        global_per_sec=float(data.get("global_per_sec") or 25),
        system_prompt=str(data.get("system_prompt") or DEFAULT_SYSTEM_PROMPT),
        bot_names=[str(x).lower() for x in (data.get("bot_names") or DEFAULTS["bot_names"])],
        db_path=str(data.get("db_path") or ""),
        root=root,
        xai_api_key=str(xai_key),
        dry_run=bool(data.get("dry_run", True)),
        reply_delay_min=float(data.get("reply_delay_min") or 2.0),
        reply_delay_max=float(data.get("reply_delay_max") or 6.5),
        takeover_pause_sec=float(data.get("takeover_pause_sec") or 900),
        voice_cloud=bool(data.get("voice_cloud", False)),
    )
    if cfg.llm_primary not in {"local", "grok", "auto"}:
        cfg.llm_primary = "local"
    if cfg.llm_primary == "auto":
        cfg.llm_primary = "local"
    if cfg.default_group_mode not in {"off", "mention", "always", "smart"}:
        cfg.default_group_mode = "smart"
    if cfg.reply_delay_max < cfg.reply_delay_min:
        cfg.reply_delay_max = cfg.reply_delay_min
    return cfg


def save_owner_into_config(root: Path, owner_id: int) -> None:
    path = root / "config.json"
    data: dict[str, Any] = {}
    if path.is_file():
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
    data["owner_id"] = int(owner_id)
    tmp = path.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    tmp.replace(path)
