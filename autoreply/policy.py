from __future__ import annotations

import re
from typing import Any, Iterable


GROUP_MODES = ("off", "mention", "always", "smart")
PRIVATE_MODE = "always"

QUESTION_RE = re.compile(
    r"(?:\?|？|"
    r"\bпочему\b|\bзачем\b|\bкак\b|\bчто\b|\bкто\b|\bгде\b|\bкогда\b|\bсколько\b|"
    r"\bможно\b|\bнужно\b|\bподскажи\b|\bпомоги\b|\bобъясни\b|\bскажи\b|"
    r"\bwhy\b|\bhow\b|\bwhat\b|\bwhen\b|\bwhere\b|\bwho\b|\bcan you\b|\bcould you\b|"
    r"\bplease\b|\bhelp\b)",
    re.IGNORECASE,
)


def chat_kind(chat: dict[str, Any] | None) -> str:
    if not chat:
        return "unknown"
    t = str(chat.get("type") or "")
    if t == "private":
        return "private"
    if t in {"group", "supergroup"}:
        return "group"
    if t == "channel":
        return "channel"
    return t or "unknown"


ZW_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff]")


def extract_text(message: dict[str, Any] | None) -> str:
    if not message:
        return ""
    for key in ("text", "caption"):
        value = message.get(key)
        if isinstance(value, str) and value.strip():
            return ZW_RE.sub("", value)
    return ""


def is_forwarded(message: dict[str, Any] | None) -> bool:
    if not message:
        return False
    return bool(
        message.get("forward_date")
        or message.get("forward_from")
        or message.get("forward_origin")
        or message.get("forward_from_chat")
        or message.get("forward_sender_name")
    )


def quoted_snippet(message: dict[str, Any] | None) -> str:
    if not message:
        return ""
    reply = message.get("reply_to_message") or {}
    if not reply:
        return ""
    body = extract_text(reply) or str(reply.get("caption") or "")
    if reply.get("photo") and not body:
        body = "[фото]"
    if reply.get("sticker") and not body:
        body = "[стикер]"
    if reply.get("voice") and not body:
        body = "[войс]"
    body = re.sub(r"\s+", " ", body).strip()
    if not body:
        return ""
    who = str((reply.get("from") or {}).get("first_name") or "").strip()
    prefix = f"ответ на {who}: " if who else "ответ на: "
    return f"[{prefix}{body[:120]}]"


def extract_visual(message: dict[str, Any] | None) -> dict[str, str] | None:
    if not message:
        return None
    photos = message.get("photo")
    if isinstance(photos, list) and photos:
        best = max(photos, key=lambda p: int((p or {}).get("file_size") or (p or {}).get("width") or 0))
        fid = (best or {}).get("file_id")
        if fid:
            return {"kind": "photo", "file_id": str(fid), "label": "[фото]"}
    sticker = message.get("sticker") or {}
    if sticker:
        if sticker.get("is_animated") or sticker.get("is_video"):
            thumb = sticker.get("thumbnail") or sticker.get("thumb") or {}
            fid = thumb.get("file_id")
        else:
            fid = sticker.get("file_id")
        if fid:
            emoji = str(sticker.get("emoji") or "").strip()
            # эмодзи стикера — единственное, что текстовая модель может «прочитать» в нём
            return {"kind": "sticker", "file_id": str(fid), "label": f"[стикер {emoji}]" if emoji else "[стикер]"}
    anim = message.get("animation") or {}
    if anim:
        thumb = anim.get("thumbnail") or anim.get("thumb") or {}
        fid = thumb.get("file_id") or anim.get("file_id")
        if fid:
            return {
                "kind": "animation",
                "file_id": str(fid),
                "video_file_id": str(anim.get("file_id") or ""),
                "label": "[гиф]",
            }
    video = message.get("video") or {}
    if video:
        thumb = video.get("thumbnail") or video.get("thumb") or {}
        fid = thumb.get("file_id") or video.get("file_id")
        if fid:
            return {
                "kind": "video",
                "file_id": str(fid),
                "video_file_id": str(video.get("file_id") or ""),
                "label": "[видео]",
            }
    video_note = message.get("video_note") or {}
    if video_note:
        thumb = video_note.get("thumbnail") or video_note.get("thumb") or {}
        fid = thumb.get("file_id") or video_note.get("file_id")
        if fid:
            return {
                "kind": "video",
                "file_id": str(fid),
                "video_file_id": str(video_note.get("file_id") or ""),
                "label": "[кружок]",
            }
    doc = message.get("document") or {}
    mime = str(doc.get("mime_type") or "")
    if mime.startswith("image/") and doc.get("file_id"):
        return {"kind": "document", "file_id": str(doc["file_id"]), "label": "[картинка]"}
    if doc.get("file_id"):
        name = str(doc.get("file_name") or "файл")[:40]
        return {"kind": "file", "file_id": str(doc["file_id"]), "label": f"[файл {name}]"}
    return None


def extract_place(message: dict[str, Any] | None) -> str:
    if not message:
        return ""
    venue = message.get("venue") or {}
    if venue.get("title"):
        extra = str(venue.get("address") or "").strip()
        return f"[место {venue['title']}" + (f", {extra}]" if extra else "]")
    if message.get("location"):
        return "[геолокация]"
    poll = message.get("poll") or {}
    if poll.get("question"):
        return f"[опрос {str(poll.get('question'))[:80]}]"
    contact = message.get("contact") or {}
    if contact.get("phone_number") or contact.get("first_name"):
        return f"[контакт {contact.get('first_name') or ''} {contact.get('phone_number') or ''}]".strip()
    return ""


def extract_voice(message: dict[str, Any] | None) -> dict[str, str] | None:
    if not message:
        return None
    voice = message.get("voice") or {}
    if voice.get("file_id"):
        return {
            "kind": "voice",
            "file_id": str(voice["file_id"]),
            "label": "[голосовое]",
            "mime": str(voice.get("mime_type") or "audio/ogg"),
        }
    audio = message.get("audio") or {}
    if audio.get("file_id"):
        return {
            "kind": "audio",
            "file_id": str(audio["file_id"]),
            "label": "[аудио]",
            "mime": str(audio.get("mime_type") or "audio/mpeg"),
        }
    return None


def is_from_bot(message: dict[str, Any] | None) -> bool:
    if not message:
        return False
    sender = message.get("from") or {}
    if sender.get("is_bot"):
        return True
    if message.get("via_bot"):
        return True
    return False


def is_service_message(message: dict[str, Any] | None) -> bool:
    if not message:
        return True
    service_keys = (
        "new_chat_members",
        "left_chat_member",
        "new_chat_title",
        "new_chat_photo",
        "delete_chat_photo",
        "group_chat_created",
        "supergroup_chat_created",
        "channel_chat_created",
        "migrate_to_chat_id",
        "migrate_from_chat_id",
        "pinned_message",
        "forum_topic_created",
        "forum_topic_closed",
        "forum_topic_reopened",
        "dice",
        "game",
        "invoice",
        "successful_payment",
        "refunded_payment",
        "gift",
        "unique_gift",
        "story",
        "giveaway",
        "giveaway_winners",
        "passport_data",
        "web_app_data",
        "users_shared",
        "chat_shared",
        "proximity_alert_triggered",
        "write_access_allowed",
        "boost_added",
        "chat_background_set",
    )
    return any(k in message for k in service_keys)


CMD_ALIASES = {
    "импорт": "import",
    "статус": "status",
    "помощь": "help",
    "хелп": "help",
    "кто": "who",
    "тон": "tone",
    "пауза": "pause",
    "продолжи": "resume",
    "старт": "start",
    "память": "memory",
    "заметка": "note",
    "чаты": "chats",
    "стиль": "style",
    "стата": "stats",
    "черновики": "drafts",
    "факты": "facts",
}


def parse_command(text: str, bot_username: str) -> tuple[str, str] | None:
    if not text:
        return None
    raw = text.strip()
    if not raw.startswith("/"):
        return None
    first, _, rest = raw.partition(" ")
    body = first[1:]
    cmd, sep, mentioned = body.partition("@")
    if sep and mentioned.lower() != bot_username.lstrip("@").lower():
        return None
    cmd = cmd.lower().strip()
    cmd = CMD_ALIASES.get(cmd, cmd)
    if not cmd or not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", cmd):
        return None
    return cmd, rest.strip()


def _entity_slice(text: str, entity: dict[str, Any]) -> str:
    offset = int(entity.get("offset") or 0)
    length = int(entity.get("length") or 0)
    # Telegram offsets are UTF-16 code units
    utf16 = text.encode("utf-16-le")
    start = offset * 2
    end = (offset + length) * 2
    try:
        return utf16[start:end].decode("utf-16-le")
    except Exception:
        return text[offset : offset + length]


def is_mention_or_reply(
    message: dict[str, Any],
    bot_username: str,
    bot_id: int,
) -> bool:
    reply = message.get("reply_to_message") or {}
    reply_from = reply.get("from") or {}
    if bot_id and reply_from.get("id") == bot_id:
        return True

    text = extract_text(message)
    uname = bot_username.lstrip("@").lower()
    entities = list(message.get("entities") or []) + list(message.get("caption_entities") or [])
    for entity in entities:
        etype = entity.get("type")
        if etype == "mention":
            frag = _entity_slice(text, entity).lstrip("@").lower()
            if frag == uname:
                return True
        elif etype == "text_mention":
            user = entity.get("user") or {}
            if bot_id and user.get("id") == bot_id:
                return True
    if uname and f"@{uname}" in text.lower():
        return True
    return False


def _name_addressed(text: str, names: Iterable[str]) -> bool:
    lowered = text.lower()
    for name in names:
        name = name.strip().lower()
        if not name:
            continue
        if re.search(rf"(^|[^\w]){re.escape(name)}([^\w]|$)", lowered, re.IGNORECASE):
            return True
    return False


def smart_should_reply(
    message: dict[str, Any],
    bot_username: str,
    bot_id: int,
    bot_names: Iterable[str],
    last_bot_ts: float = 0.0,
    now: float = 0.0,
    followup_window_sec: float = 180.0,
) -> bool:
    if is_mention_or_reply(message, bot_username, bot_id):
        return True
    text = extract_text(message).strip()
    if not text:
        return False
    if _name_addressed(text, bot_names):
        return True
    if QUESTION_RE.search(text):
        return True
    if last_bot_ts and now and (now - last_bot_ts) <= followup_window_sec and len(text) <= 240:
        return True
    return False


def should_autoreply(
    kind: str,
    mode: str,
    message: dict[str, Any],
    bot_username: str,
    bot_id: int,
    bot_names: Iterable[str],
    last_bot_ts: float = 0.0,
    now: float = 0.0,
) -> bool:
    if is_from_bot(message) or is_service_message(message):
        return False
    if kind == "channel":
        return False
    if kind == "private":
        return True
    mode = (mode or "smart").lower()
    if mode == "off":
        return False
    if mode == "always":
        return True
    if mode == "mention":
        return is_mention_or_reply(message, bot_username, bot_id)
    if mode == "smart":
        return smart_should_reply(
            message,
            bot_username=bot_username,
            bot_id=bot_id,
            bot_names=bot_names,
            last_bot_ts=last_bot_ts,
            now=now,
        )
    return False


def is_privileged(user_id: int, owner_id: int, admin_ids: Iterable[int]) -> bool:
    if owner_id and user_id == owner_id:
        return True
    return user_id in set(admin_ids)


def is_owner(user_id: int, owner_id: int) -> bool:
    return bool(owner_id) and user_id == owner_id
