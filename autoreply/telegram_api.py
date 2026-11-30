from __future__ import annotations

from typing import Any, Callable

from .httputil import HttpError, http_bytes, http_json, http_multipart
from .rate_limit import RateLimiter
from .splitter import split_message

ALLOWED_UPDATES = [
    "message",
    "edited_message",
    "my_chat_member",
    "chat_member",
    "business_connection",
    "business_message",
    "edited_business_message",
    "deleted_business_messages",
]


class TelegramError(Exception):
    def __init__(self, status: int, description: str, retry_after: float | None = None):
        super().__init__(description)
        self.status = status
        self.description = description
        self.retry_after = retry_after


class TelegramAPI:
    def __init__(
        self,
        token: str,
        limiter: RateLimiter | None = None,
        sleeper: Callable[[float], None] | None = None,
    ):
        self.token = token
        self.base = f"https://api.telegram.org/bot{token}"
        self.limiter = limiter or RateLimiter()
        self._sleep = sleeper

    def call(self, method: str, payload: dict[str, Any] | None = None, timeout: float = 35.0) -> Any:
        url = f"{self.base}/{method}"
        try:
            data = http_json("POST", url, payload or {}, timeout=timeout, retries=3, sleeper=self._sleep)
        except HttpError as exc:
            retry_after = exc.retry_after
            if not retry_after:
                try:
                    parsed = __import__("json").loads(exc.body)
                    params = parsed.get("parameters") or {}
                    if "retry_after" in params:
                        retry_after = float(params["retry_after"])
                except Exception:
                    retry_after = exc.retry_after
            if retry_after:
                self.limiter.record_429(retry_after)
            raise TelegramError(exc.status, exc.body, retry_after) from exc
        if not isinstance(data, dict) or not data.get("ok"):
            desc = ""
            if isinstance(data, dict):
                desc = str(data.get("description") or data)
            raise TelegramError(0, desc or "telegram error")
        return data.get("result")

    def get_me(self) -> dict[str, Any]:
        return self.call("getMe", {}, timeout=20)

    def get_webhook_info(self) -> dict[str, Any]:
        result = self.call("getWebhookInfo", {}, timeout=20)
        return result if isinstance(result, dict) else {}

    def get_updates(self, offset: int | None, timeout: int) -> list[dict[str, Any]]:
        payload: dict[str, Any] = {
            "timeout": int(timeout),
            "allowed_updates": ALLOWED_UPDATES,
        }
        if offset is not None:
            payload["offset"] = int(offset)
        result = self.call("getUpdates", payload, timeout=timeout + 10)
        return list(result or [])

    def get_business_connection(self, business_connection_id: str) -> dict[str, Any]:
        return self.call("getBusinessConnection", {"business_connection_id": business_connection_id}, timeout=20)

    def set_my_commands(self, commands: list[dict[str, str]]) -> bool:
        return bool(self.call("setMyCommands", {"commands": commands}))

    def set_my_name(self, name: str) -> bool:
        return bool(self.call("setMyName", {"name": name}, timeout=20))

    def get_file(self, file_id: str) -> dict[str, Any]:
        result = self.call("getFile", {"file_id": file_id}, timeout=20)
        return result if isinstance(result, dict) else {}

    def download_file(self, file_path: str) -> bytes:
        path = str(file_path or "").replace("\\", "/").lstrip("/")
        if not path or ".." in path.split("/") or ":" in path:
            return b""
        url = f"https://api.telegram.org/file/bot{self.token}/{path}"
        return http_bytes(url, timeout=45, retries=2, sleeper=self._sleep)

    def send_chat_action(
        self,
        chat_id: int,
        action: str = "typing",
        business_connection_id: str | None = None,
    ) -> None:
        payload: dict[str, Any] = {"chat_id": chat_id, "action": action}
        if business_connection_id:
            payload["business_connection_id"] = business_connection_id
        try:
            self.call("sendChatAction", payload, timeout=15)
        except Exception:
            return

    def send_message(
        self,
        chat_id: int,
        text: str,
        reply_to: int | None = None,
        business_connection_id: str | None = None,
    ) -> list[dict[str, Any]]:
        sent: list[dict[str, Any]] = []
        for part in split_message(text):
            self.limiter.wait_for(chat_id)
            payload: dict[str, Any] = {
                "chat_id": chat_id,
                "text": part,
                "disable_web_page_preview": True,
            }
            if reply_to:
                payload["reply_to_message_id"] = reply_to
                payload["allow_sending_without_reply"] = True
                reply_to = None
            if business_connection_id:
                payload["business_connection_id"] = business_connection_id
            sent.append(self.call("sendMessage", payload, timeout=30))
        return sent

    DICE_EMOJI = frozenset({"🎲", "🎯", "🏀", "⚽", "🎳", "🎰"})

    def send_dice(self, chat_id: int, emoji: str, business_connection_id: str | None = None) -> dict[str, Any]:
        """Telegram's own animated dice; the result is random on Telegram's side."""
        if emoji not in self.DICE_EMOJI:
            raise ValueError(f"unsupported dice emoji {emoji!r}")
        self.limiter.wait_for(chat_id)
        payload: dict[str, Any] = {"chat_id": chat_id, "emoji": emoji}
        if business_connection_id:
            payload["business_connection_id"] = business_connection_id
        result = self.call("sendDice", payload, timeout=30)
        return result if isinstance(result, dict) else {}

    def send_sticker(
        self,
        chat_id: int,
        sticker: str | bytes,
        business_connection_id: str | None = None,
        emoji: str | None = None,
        filename: str = "sticker.webp",
    ) -> dict[str, Any]:
        self.limiter.wait_for(chat_id)
        if isinstance(sticker, bytes):
            fields = {"chat_id": str(chat_id)}
            if business_connection_id:
                fields["business_connection_id"] = business_connection_id
            if emoji:
                fields["emoji"] = emoji
            ctype = "image/webp"
            if filename.endswith(".webm"):
                ctype = "video/webm"
            elif filename.endswith(".tgs"):
                ctype = "application/x-tgsticker"
            data = http_multipart(
                f"{self.base}/sendSticker",
                fields,
                [("sticker", filename, ctype, sticker)],
                timeout=60,
            )
            if not isinstance(data, dict) or not data.get("ok"):
                desc = ""
                if isinstance(data, dict):
                    desc = str(data.get("description") or data)
                raise TelegramError(0, desc or "sendSticker failed")
            result = data.get("result")
            return result if isinstance(result, dict) else {}
        payload: dict[str, Any] = {"chat_id": chat_id, "sticker": sticker}
        if business_connection_id:
            payload["business_connection_id"] = business_connection_id
        result = self.call("sendSticker", payload, timeout=30)
        return result if isinstance(result, dict) else {}

    def send_photo(
        self,
        chat_id: int,
        photo: bytes,
        caption: str | None = None,
        business_connection_id: str | None = None,
        filename: str = "photo.jpg",
    ) -> dict[str, Any]:
        self.limiter.wait_for(chat_id)
        fields = {"chat_id": str(chat_id)}
        if caption:
            fields["caption"] = caption[:900]
        if business_connection_id:
            fields["business_connection_id"] = business_connection_id
        data = http_multipart(
            f"{self.base}/sendPhoto",
            fields,
            [("photo", filename, "image/jpeg", photo)],
            timeout=60,
        )
        if not isinstance(data, dict) or not data.get("ok"):
            desc = ""
            if isinstance(data, dict):
                desc = str(data.get("description") or data)
            raise TelegramError(0, desc or "sendPhoto failed")
        result = data.get("result")
        return result if isinstance(result, dict) else {}

    def delete_business_messages(self, business_connection_id: str, message_ids: list[int]) -> bool:
        return bool(
            self.call(
                "deleteBusinessMessages",
                {"business_connection_id": business_connection_id, "message_ids": [int(x) for x in message_ids]},
                timeout=20,
            )
        )

    def edit_business_text(self, chat_id: int, message_id: int, text: str, business_connection_id: str) -> None:
        """Edit a message this bot sent on behalf of the business account (used by the animations)."""
        self.limiter.wait_for(chat_id)
        self.call(
            "editMessageText",
            {
                "chat_id": chat_id,
                "message_id": int(message_id),
                "text": text,
                "business_connection_id": business_connection_id,
            },
            timeout=20,
        )

    def set_business_name(self, business_connection_id: str, first_name: str, last_name: str = "") -> bool:
        payload: dict[str, Any] = {"business_connection_id": business_connection_id, "first_name": first_name}
        if last_name:
            payload["last_name"] = last_name
        return bool(self.call("setBusinessAccountName", payload, timeout=20))

    def set_business_bio(self, business_connection_id: str, bio: str) -> bool:
        payload: dict[str, Any] = {"business_connection_id": business_connection_id}
        if bio:
            payload["bio"] = bio  # omitted = empty bio
        return bool(self.call("setBusinessAccountBio", payload, timeout=20))

    RESENDABLE = frozenset({"photo", "video", "video_note", "voice", "audio", "animation", "document", "sticker"})

    def send_media_by_id(self, chat_id: int, kind: str, file_id: str) -> dict[str, Any]:
        """Send a file this bot has already received (by its file_id) to a chat, e.g. a deleted photo to its owner."""
        if kind not in self.RESENDABLE or not file_id:
            raise ValueError(f"cannot resend {kind!r}")
        method = "send" + "".join(part.title() for part in kind.split("_"))
        self.limiter.wait_for(chat_id)
        result = self.call(method, {"chat_id": chat_id, kind: file_id}, timeout=30)
        return result if isinstance(result, dict) else {}

    def set_message_reaction(
        self,
        chat_id: int,
        message_id: int,
        emoji: str = "👍",
        business_connection_id: str | None = None,
    ) -> None:
        self.limiter.wait_for(chat_id)
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": int(message_id),
            "reaction": [{"type": "emoji", "emoji": emoji}],
        }
        if business_connection_id:
            payload["business_connection_id"] = business_connection_id
        try:
            self.call("setMessageReaction", payload, timeout=15)
        except Exception:
            return

    def read_business_message(
        self,
        business_connection_id: str,
        chat_id: int,
        message_id: int,
    ) -> None:
        try:
            self.call(
                "readBusinessMessage",
                {
                    "business_connection_id": business_connection_id,
                    "chat_id": chat_id,
                    "message_id": int(message_id),
                },
                timeout=15,
            )
        except Exception:
            return

    def delete_message(self, chat_id: int, message_id: int) -> None:
        try:
            self.call("deleteMessage", {"chat_id": chat_id, "message_id": message_id}, timeout=15)
        except Exception:
            return

    def get_chat_administrators(self, chat_id: int) -> list[dict[str, Any]]:
        result = self.call("getChatAdministrators", {"chat_id": chat_id}, timeout=20)
        return list(result or [])

    def answer_unavailable(
        self,
        chat_id: int,
        reply_to: int | None,
        reason: str,
        business_connection_id: str | None = None,
    ) -> None:
        text = "ща не в сети, напиши ещё раз чуть позже"
        self.send_message(chat_id, text, reply_to=reply_to, business_connection_id=business_connection_id)
