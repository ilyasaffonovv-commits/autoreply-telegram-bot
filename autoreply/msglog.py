"""Cards for edited / deleted messages in the owner's Telegram Business chats.

Telegram tells the bot only *that* something changed (a deleted-messages update carries ids and no text), so incoming
messages are remembered for a while in the local database and shown to the owner when they are edited or removed."""
from __future__ import annotations

from typing import Any

MEDIA_KEYS = (
    ("photo", "фото"),
    ("video", "видео"),
    ("video_note", "кружок"),
    ("voice", "голосовое"),
    ("audio", "аудио"),
    ("animation", "гифка"),
    ("document", "файл"),
    ("sticker", "стикер"),
)
KIND_LABEL = dict(MEDIA_KEYS)
MAX_TEXT = 4000
MAX_CARD_ITEMS = 10


def message_media(message: dict[str, Any]) -> tuple[str, str]:
    """('photo', file_id) for a media message, ('text', '') otherwise."""
    for key, _label in MEDIA_KEYS:
        value = message.get(key)
        if key == "photo" and isinstance(value, list) and value:
            best = value[-1] if isinstance(value[-1], dict) else {}
            if best.get("file_id"):
                return "photo", str(best["file_id"])
        elif isinstance(value, dict) and value.get("file_id"):
            return key, str(value["file_id"])
    return "text", ""


def person_name(user: dict[str, Any] | None, chat: dict[str, Any] | None = None) -> str:
    src = user or {}
    name = " ".join(str(x) for x in (src.get("first_name"), src.get("last_name")) if x).strip()
    if not name and chat:
        name = " ".join(str(x) for x in (chat.get("first_name"), chat.get("last_name")) if x).strip()
    return name or str(src.get("username") or (chat or {}).get("username") or "без имени")


def chat_link(username: str | None, user_id: int | None) -> str:
    if username:
        return f"https://t.me/{str(username).lstrip('@')}"
    return f"tg://user?id={int(user_id)}" if user_id else ""


def _who(name: str, username: str | None) -> str:
    return f"{name} (@{str(username).lstrip('@')})" if username else name


def shown(text: str, kind: str) -> str:
    """What a stored message looks like inside a card: its text, or a [label] for media, or both."""
    text = (text or "").strip()
    label = KIND_LABEL.get(kind)
    if label and text:
        return f"[{label}] {text}"
    if label:
        return f"[{label}]"
    return text or "[пусто]"


def edit_card(name: str, username: str | None, user_id: int | None, old: str | None, new: str) -> str:
    lines = [f"✏️ Изменено сообщение пользователя {_who(name, username)}", ""]
    lines += ["Старый текст:", old if old is not None else "не сохранён (сообщение пришло до запуска журнала)", ""]
    lines += ["Новый текст:", new]
    link = chat_link(username, user_id)
    if link:
        lines += ["", f"Перейти в чат: {link}"]
    return "\n".join(lines)


def delete_card(name: str, username: str | None, user_id: int | None, items: list[str]) -> str:
    """Only messages the bot actually saw are listed: it cannot tell which unknown ids were the owner's own."""
    head = (
        f"🗑 Удалено сообщение пользователя {_who(name, username)}"
        if len(items) == 1
        else f"🗑 Удалено сообщений пользователя {_who(name, username)}: {len(items)}"
    )
    lines = [head, ""]
    for text in items[:MAX_CARD_ITEMS]:
        lines += [text, ""]
    rest = len(items) - MAX_CARD_ITEMS
    if rest > 0:
        lines += [f"…и ещё {rest}", ""]
    link = chat_link(username, user_id)
    if link:
        lines.append(f"Перейти в чат: {link}")
    return "\n".join(lines).rstrip()
