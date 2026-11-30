from __future__ import annotations

from typing import Any

from autoreply.llm import LLMResult, LLMUnavailable


class FakeTelegram:
    def __init__(self):
        self.sent: list[dict[str, Any]] = []
        self.actions: list[tuple[int, str, str | None]] = []
        self.admins: dict[int, list[dict[str, Any]]] = {}
        self.me = {
            "id": 1001,
            "is_bot": True,
            "first_name": "Owner AI Assistant",
            "username": "YourAutoReplyBot",
            "can_connect_to_business": True,
        }
        self.raise_on_send = False
        self.connections: dict[str, dict[str, Any]] = {}
        self.reactions: list[dict[str, Any]] = []

    def get_me(self) -> dict[str, Any]:
        return self.me

    def send_message(self, chat_id: int, text: str, reply_to: int | None = None, business_connection_id: str | None = None):
        if self.raise_on_send:
            raise RuntimeError("send failed")
        item = {
            "chat_id": chat_id,
            "text": text,
            "reply_to": reply_to,
            "business_connection_id": business_connection_id,
        }
        self.sent.append(item)
        return [{"message_id": len(self.sent), **item}]

    def send_sticker(
        self,
        chat_id: int,
        sticker: str | bytes,
        business_connection_id: str | None = None,
        emoji: str | None = None,
        filename: str = "sticker.webp",
    ):
        file_id = sticker if isinstance(sticker, str) else f"up-{len(self.sent)+1}"
        item = {
            "chat_id": chat_id,
            "sticker": file_id,
            "business_connection_id": business_connection_id,
            "emoji": emoji,
        }
        self.sent.append(item)
        return {
            "message_id": len(self.sent),
            "sticker": {"file_id": file_id, "file_unique_id": file_id, "emoji": emoji or "🙂"},
        }

    def send_photo(
        self,
        chat_id: int,
        photo: bytes,
        caption: str | None = None,
        business_connection_id: str | None = None,
        filename: str = "photo.jpg",
    ):
        item = {
            "chat_id": chat_id,
            "photo": True,
            "caption": caption,
            "size": len(photo or b""),
            "business_connection_id": business_connection_id,
        }
        self.sent.append(item)
        return {"message_id": len(self.sent), **item}

    def send_dice(self, chat_id: int, emoji: str, business_connection_id: str | None = None):
        item = {"chat_id": chat_id, "dice": emoji, "business_connection_id": business_connection_id}
        self.sent.append(item)
        return {"message_id": len(self.sent), **item}

    def edit_business_text(self, chat_id: int, message_id: int, text: str, business_connection_id: str) -> None:
        if getattr(self, "raise_on_edit", False):
            raise RuntimeError("edit refused")
        self.edits = getattr(self, "edits", []) + [(chat_id, message_id, text, business_connection_id)]

    def delete_business_messages(self, business_connection_id: str, message_ids: list[int]) -> bool:
        if getattr(self, "raise_on_delete", False):
            raise RuntimeError("no delete right")
        self.deleted_business = getattr(self, "deleted_business", []) + [(business_connection_id, list(message_ids))]
        return True

    def set_business_name(self, business_connection_id: str, first_name: str, last_name: str = "") -> bool:
        self.profile_calls = getattr(self, "profile_calls", []) + [("name", business_connection_id, first_name, last_name)]
        return True

    def set_business_bio(self, business_connection_id: str, bio: str) -> bool:
        self.profile_calls = getattr(self, "profile_calls", []) + [("bio", business_connection_id, bio)]
        return True

    def send_media_by_id(self, chat_id: int, kind: str, file_id: str):
        item = {"chat_id": chat_id, "resent": kind, "file_id": file_id}
        self.sent.append(item)
        return {"message_id": len(self.sent), **item}

    def set_message_reaction(
        self,
        chat_id: int,
        message_id: int,
        emoji: str = "👍",
        business_connection_id: str | None = None,
    ) -> None:
        self.reactions.append(
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "emoji": emoji,
                "business_connection_id": business_connection_id,
            }
        )

    def read_business_message(self, business_connection_id: str, chat_id: int, message_id: int) -> None:
        self.actions.append((chat_id, "read", business_connection_id))

    def delete_message(self, chat_id: int, message_id: int) -> None:
        return

    def send_chat_action(self, chat_id: int, action: str = "typing", business_connection_id: str | None = None) -> None:
        self.actions.append((chat_id, action, business_connection_id))

    def get_chat_administrators(self, chat_id: int):
        return self.admins.get(chat_id, [])

    def answer_unavailable(
        self,
        chat_id: int,
        reply_to: int | None,
        reason: str,
        business_connection_id: str | None = None,
    ) -> None:
        self.send_message(chat_id, f"LLM unavailable: {reason}", reply_to, business_connection_id)

    def get_updates(self, offset, timeout):
        return []

    def set_my_commands(self, commands):
        return True

    def set_my_name(self, name: str):
        self.me["first_name"] = name
        return True

    def get_business_connection(self, business_connection_id: str) -> dict[str, Any]:
        return self.connections.get(business_connection_id) or {
            "id": business_connection_id,
            "user": {"id": 1, "first_name": "Owner"},
            "user_chat_id": 1,
            "is_enabled": True,
            "can_reply": True,
        }

    def get_file(self, file_id: str) -> dict[str, Any]:
        return {"file_id": file_id, "file_path": f"photos/{file_id}.jpg", "file_size": 128}

    def download_file(self, file_path: str) -> bytes:
        return (b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00" + b"\x00" * 16 + b"\xff\xd9")


class FakeLLM:
    def __init__(self, text: str = "ответ модели", fail: bool = False):
        self.text = text
        self.fail = fail
        self.calls: list[Any] = []
        self.last_provider = "fake"
        self.ollama_model = "qwen2.5:0.5b"
        self.llm_primary = "local"
        self.boom_once = False

    def describe_image(self, images):
        return ""

    def generate(self, messages, system, images=None):
        self.calls.append({"messages": messages, "system": system, "images": images})
        if self.boom_once:
            self.boom_once = False
            raise RuntimeError("transient")
        if self.fail:
            raise LLMUnavailable("ollama down")
        return LLMResult(text=self.text, provider="fake", model=self.ollama_model)

    def health(self):
        return {"ollama_ok": not self.fail, "models": ["qwen2.5:0.5b"]}

    def transcribe(self, raw: bytes, filename: str = "voice.ogg", mime: str = "audio/ogg") -> str:
        return "это голосовое привет че как"

    def pick_model(self, available):
        from autoreply.llm import LLM

        helper = LLM("http://127.0.0.1:9", self.ollama_model, timeout=1, xai_fallback=False)
        return helper.pick_model(available)


def user_msg(
    text: str,
    *,
    chat_id: int = 10,
    user_id: int = 100,
    chat_type: str = "private",
    username: str = "alice",
    is_bot: bool = False,
    message_id: int = 1,
    reply_to_bot: bool = False,
    entities: list | None = None,
    title: str | None = None,
):
    chat = {"id": chat_id, "type": chat_type}
    if chat_type != "private":
        chat["title"] = title or "Test Group"
    else:
        chat["username"] = username
    message = {
        "message_id": message_id,
        "date": 1,
        "chat": chat,
        "from": {
            "id": user_id,
            "is_bot": is_bot,
            "first_name": "Alice",
            "username": username,
        },
        "text": text,
    }
    if entities:
        message["entities"] = entities
    if reply_to_bot:
        message["reply_to_message"] = {
            "message_id": 9,
            "from": {"id": 100000001, "is_bot": True, "username": "YourAutoReplyBot"},
            "text": "prev",
        }
    return {"update_id": message_id, "message": message}


def business_msg(
    text: str,
    *,
    chat_id: int = 200,
    user_id: int = 200,
    owner_id: int = 1,
    conn_id: str = "bc-1",
    message_id: int = 1,
    username: str = "contact",
    first_name: str = "Alex",
    echo: bool = False,
    from_owner: bool = False,
    photo: bool = False,
    sticker: bool = False,
    voice: bool = False,
):
    sender_id = owner_id if from_owner else user_id
    message = {
        "message_id": message_id,
        "date": 1,
        "business_connection_id": conn_id,
        "chat": {"id": chat_id, "type": "private", "username": username, "first_name": first_name},
        "from": {
            "id": sender_id,
            "is_bot": False,
            "first_name": "Owner" if from_owner else first_name,
            "username": "me" if from_owner else username,
        },
        "text": text,
    }
    if photo:
        message["photo"] = [
            {"file_id": "ph-small", "width": 90, "height": 90, "file_size": 80},
            {"file_id": "ph-big", "width": 800, "height": 600, "file_size": 40000},
        ]
        if not text:
            message.pop("text", None)
    if sticker:
        message["sticker"] = {"file_id": "st-1", "is_animated": False, "is_video": False, "width": 512, "height": 512}
        if not text:
            message.pop("text", None)
    if voice:
        message["voice"] = {"file_id": "vc-1", "duration": 3, "mime_type": "audio/ogg"}
        if not text:
            message.pop("text", None)
    if echo:
        message["sender_business_bot"] = {"id": 100000001, "is_bot": True, "username": "YourAutoReplyBot"}
        message["from"]["id"] = owner_id
    return {"update_id": message_id, "business_message": message}


def business_connection_update(*, conn_id: str = "bc-1", enabled: bool = True, user_id: int = 1, can_reply: bool = True):
    return {
        "update_id": 9000,
        "business_connection": {
            "id": conn_id,
            "user": {"id": user_id, "is_bot": False, "first_name": "Owner", "username": "owner"},
            "user_chat_id": user_id,
            "date": 1,
            "is_enabled": enabled,
            "can_reply": can_reply,
            "rights": {"can_reply": can_reply},
        },
    }
