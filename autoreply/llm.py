from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urljoin

from .httputil import HttpError, http_json, http_multipart


def clip_system(text: str, limit: int = 1800, tail: int = 700) -> str:
    raw = (text or "").strip()
    if len(raw) <= limit:
        return raw
    tail = min(tail, limit // 2)
    head = max(200, limit - tail - 8)
    return raw[:head].rstrip() + "\n…\n" + raw[-tail:].lstrip()


THINK_RE = re.compile(r"<think>[\s\S]*?</think>", re.I)


# Служебный переключатель Qwen3: при повторе запроса его дописываем к вопросу, а модель иногда отвечает им самим.
# Одна модель на все боты ноутбука (другие локальные боты): тот же файл весов и тот же num_ctx,
# иначе Ollama перезагружает её на каждом чужом запросе (60-90 с). -1 = держать в видеопамяти всегда.
SHARED_CTX = 8192
KEEP_ALIVE = -1
NOTHINK_RE = re.compile(r"(?i)(?<![\w/])/(?:no_)?think\b")


def strip_think(text: str) -> str:
    return NOTHINK_RE.sub("", THINK_RE.sub("", text or "")).strip()


def message_text(msg: dict[str, Any] | None) -> str:
    if not msg:
        return ""
    content = msg.get("content")
    if isinstance(content, list):
        bits: list[str] = []
        for part in content:
            if isinstance(part, str):
                bits.append(part)
            elif isinstance(part, dict):
                bits.append(str(part.get("text") or part.get("content") or ""))
        content = " ".join(bits)
    return strip_think(str(content or ""))


class LLMError(Exception):
    pass


class LLMUnavailable(LLMError):
    pass


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str
    used_fallback: bool = False


def _with_images(messages: list[dict[str, Any]], images: list[dict[str, str]] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [dict(m) for m in messages]
    if not images:
        return out
    for i in range(len(out) - 1, -1, -1):
        if out[i].get("role") == "user":
            text = str(out[i].get("content") or "").strip() or "смотри что прислали, ответь коротко как в личке"
            parts: list[dict[str, Any]] = [{"type": "text", "text": text}]
            for img in images:
                mime = img.get("mime") or "image/jpeg"
                b64 = img.get("b64") or ""
                if not b64:
                    continue
                parts.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
            if len(parts) > 1:
                out[i] = {"role": "user", "content": parts}
            break
    return out


class LLM:
    # Сколько системного промпта уходит локальной модели. Раньше было 1600/700: из ~3700 символов
    # персоны до модели не доходили карточка стиля, запреты и почти все факты.
    LOCAL_SYSTEM_LIMIT = 4800
    LOCAL_SYSTEM_TAIL = 2400

    def __init__(
        self,
        ollama_url: str,
        ollama_model: str,
        timeout: float = 180.0,
        xai_fallback: bool = True,
        xai_url: str = "https://api.x.ai/v1",
        xai_model: str = "grok-4.5",
        xai_api_key: str = "",
        sleeper: Callable[[float], None] | None = None,
        voice_cloud: bool = False,
        llm_primary: str = "local",
    ):
        self.ollama_url = ollama_url.rstrip("/")
        self.ollama_model = ollama_model
        self.timeout = timeout
        self.xai_fallback = xai_fallback
        self.vision_model = os.environ.get("VISION_MODEL", "qwen2.5vl-cpu")
        self.xai_url = xai_url.rstrip("/")
        self.xai_model = xai_model
        self.xai_api_key = xai_api_key
        self._sleep = sleeper
        self.voice_cloud = voice_cloud
        self.llm_primary = (llm_primary or "local").lower()
        self.last_error: str = ""
        self.last_provider: str = ""
        self.last_ok: bool = False
        self._xai_dead_until = 0.0

    def health(self) -> dict[str, Any]:
        info: dict[str, Any] = {
            "ollama_url": self.ollama_url,
            "ollama_model": self.ollama_model,
            "ollama_ok": False,
            "models": [],
            "xai_configured": bool(self.xai_api_key) and self.xai_fallback,
            "llm_primary": self.llm_primary,
            "last_error": self.last_error,
            "last_provider": self.last_provider,
        }
        try:
            data = http_json("GET", f"{self.ollama_url}/api/tags", timeout=5, retries=1, sleeper=self._sleep)
            models = []
            if isinstance(data, dict):
                for item in data.get("models") or []:
                    name = item.get("name") or item.get("model")
                    if name:
                        models.append(name)
            info["ollama_ok"] = True
            info["models"] = models
        except Exception as exc:
            info["ollama_error"] = str(exc)
        return info

    def describe_image(self, images: list[dict[str, str]] | None) -> str:
        """Короткое описание фото видящей моделью (VISION_MODEL). Текстовая модель картинок не видит, поэтому
        описание передаётся ей как текст. Пустая строка, если картинки нет или модель не ответила."""
        b64s = [str(img.get("b64") or "") for img in (images or []) if img.get("b64")][:1]
        if not b64s:
            return ""
        body = {
            "model": self.vision_model,
            "messages": [{
                "role": "user",
                "content": "Что изображено на фото? Ответь одной короткой фразой по-русски, без выдумок.",
                "images": b64s,
            }],
            "stream": False,
            "think": False,
            "keep_alive": KEEP_ALIVE,  # на процессоре (qwen2.5vl-cpu): основную модель из видеопамяти не выталкивает
            "options": {"temperature": 0.2, "num_predict": 60, "num_ctx": 2048},
        }
        try:
            data = http_json("POST", f"{self.ollama_url}/api/chat", body, timeout=170, retries=0, sleeper=self._sleep)
        except Exception as exc:  # noqa: BLE001 — без описания бот просто ответит без картинки
            self.last_error = f"vision: {exc}"
            return ""
        msg = data.get("message") if isinstance(data, dict) else None
        lines = strip_think(str((msg or {}).get("content") or "")).strip().splitlines()
        return lines[0][:200] if lines else ""

    def warmup(self) -> None:
        try:
            http_json(
                "POST",
                f"{self.ollama_url}/api/chat",
                {
                    "model": self.ollama_model,
                    "messages": [{"role": "user", "content": "ок /no_think"}],
                    "stream": False,
                    "think": False,
                    "keep_alive": KEEP_ALIVE,
                    "options": {"num_predict": 1, "num_ctx": SHARED_CTX, "temperature": 0},
                },
                timeout=170,
                retries=1,
                sleeper=self._sleep,
            )
            self.last_ok = True
        except Exception as exc:
            self.last_error = f"warmup: {exc}"

    def pick_model(self, available: list[str]) -> str:
        if not available:
            return self.ollama_model
        lowered = {name.lower(): name for name in available}
        for preferred in (
            (self.ollama_model or "").lower(),
            "qwen3.5:4b",
            "qwen3.5:4b:latest",
            "qwen3:8b",
            "qwen3:8b:latest",
            "qwen3:8b-instruct",
        ):
            if preferred and preferred in lowered:
                return lowered[preferred]
        for name in available:
            low = name.lower()
            if low.startswith("qwen3.5"):
                return name
        for name in available:
            if name.lower().startswith("qwen3:8b"):
                return name
        for name in available:
            if "qwen3" in name.lower():
                return name
        for name in available:
            if "qwen" in name.lower():
                return name
        return available[0]

    def _xai_ready(self) -> bool:
        if not (self.xai_fallback and self.xai_api_key):
            return False
        if time.time() < self._xai_dead_until:
            return False
        return True

    def generate(
        self,
        messages: list[dict[str, Any]],
        system: str,
        images: list[dict[str, str]] | None = None,
    ) -> LLMResult:
        primary = (self.llm_primary or "local").lower()
        grok_first = primary == "grok" and self._xai_ready()
        if grok_first:
            try:
                return self._xai_chat(messages, system, images)
            except Exception as exc:
                self.last_error = f"xai: {exc}"
                if images:
                    try:
                        return self._xai_chat(messages, system, None)
                    except Exception as exc2:
                        self.last_error = f"xai: {exc}; retry-text: {exc2}"
                try:
                    result = self._ollama_chat(messages, system, images)
                    result.used_fallback = True
                    return result
                except Exception as ollama_exc:
                    self.last_ok = False
                    self.last_error = f"{self.last_error}; ollama: {ollama_exc}"
                    raise LLMUnavailable(self.last_error) from ollama_exc
        try:
            return self._ollama_chat(messages, system, images)
        except Exception as exc:
            self.last_error = f"ollama: {exc}"
            if self._xai_ready():
                try:
                    result = self._xai_chat(messages, system, images)
                    result.used_fallback = True
                    return result
                except Exception as xai_exc:
                    self.last_error = f"{self.last_error}; xai: {xai_exc}"
            self.last_ok = False
            raise LLMUnavailable(self.last_error) from exc

    def _ollama_chat(
        self,
        messages: list[dict[str, Any]],
        system: str,
        images: list[dict[str, str]] | None = None,
    ) -> LLMResult:
        payload_messages: list[dict[str, Any]] = []
        if system:
            payload_messages.append(
                {
                    "role": "system",
                    "content": clip_system(system, self.LOCAL_SYSTEM_LIMIT, tail=self.LOCAL_SYSTEM_TAIL)
                    + "\nОдна короткая реплика, без рассуждений.",
                }
            )
        for m in messages[-6:]:
            content = m.get("content") or ""
            if isinstance(content, list):
                content = " ".join(
                    str(p.get("text") or "") for p in content if isinstance(p, dict)
                ).strip()
            item: dict[str, Any] = {"role": m.get("role") or "user", "content": str(content)[:400]}
            payload_messages.append(item)
        if images:
            last = payload_messages[-1] if payload_messages else None
            b64s = [str(img.get("b64") or "") for img in images if img.get("b64")][:1]
            if last and last.get("role") == "user" and b64s:
                last = dict(last)
                last["images"] = b64s
                payload_messages[-1] = last
        payload = {
            "model": self.ollama_model,
            "messages": payload_messages,
            "stream": False,
            "think": False,
            "keep_alive": KEEP_ALIVE,
            "options": {"temperature": 0.7, "num_ctx": SHARED_CTX, "num_predict": 80},
        }
        url = f"{self.ollama_url}/api/chat"

        def _post(body: dict[str, Any]) -> Any:
            return http_json(
                "POST",
                url,
                body,
                timeout=min(float(self.timeout), 170.0),  # холодная загрузка 8B-модели на 8 ГБ занимает 60-90 с
                retries=1,
                sleeper=self._sleep,
            )

        data: Any = None
        last_exc: Exception | None = None
        attempts = [payload]
        if payload_messages and payload_messages[-1].get("images"):
            stripped = dict(payload)
            msgs = [dict(m) for m in payload_messages]
            msgs[-1].pop("images", None)
            stripped["messages"] = msgs
            attempts.append(stripped)
        for body in attempts:
            try:
                try:
                    data = _post(body)
                except HttpError as first:
                    # the model failed to start because the GPU was full for a moment (another bot / Codex): wait and retry
                    if first.status < 500 or "memory" not in (first.body or "").lower():
                        raise
                    for pause in (6.0, 15.0):
                        (self._sleep or time.sleep)(pause)
                        try:
                            data = _post(body)
                            break
                        except HttpError as again:
                            first = again
                    else:
                        raise first
                if isinstance(data, dict):
                    break
            except HttpError as exc:
                last_exc = exc
                if exc.status not in {400, 404}:
                    raise LLMUnavailable(f"Ollama HTTP {exc.status}: {exc.body[:240]}") from exc
                blob = (exc.body or "").lower()
                if "context" in blob or "n_ctx" in blob or "n_prompt" in blob:
                    compact = dict(payload)
                    sys_msg = {"role": "system", "content": clip_system(system, 900, 400)}
                    hist = [dict(m) for m in payload_messages if m.get("role") != "system"][-3:]
                    for m in hist:
                        m.pop("images", None)
                        m["content"] = str(m.get("content") or "")[:180]
                    compact["messages"] = [sys_msg] + hist
                    compact["options"] = {"temperature": 0.7, "num_ctx": SHARED_CTX, "num_predict": 80}
                    try:
                        data = _post(compact)
                        if isinstance(data, dict):
                            break
                    except HttpError as exc2:
                        last_exc = exc2
        if not isinstance(data, dict) and last_exc is not None:
            health = self.health()
            picked = self.pick_model(list(health.get("models") or []))
            if picked and picked != self.ollama_model:
                payload["model"] = picked
                try:
                    data = _post(payload)
                except HttpError as exc2:
                    raise LLMUnavailable(f"Ollama HTTP {exc2.status}: {exc2.body[:240]}") from exc2
            else:
                raise LLMUnavailable(
                    f"Ollama HTTP {last_exc.status}: {last_exc.body[:240]}"
                ) from last_exc
        if not isinstance(data, dict):
            raise LLMUnavailable("Ollama returned a non-object")
        msg = data.get("message") or {}
        text = message_text(msg if isinstance(msg, dict) else {})
        if not text:
            # Пустой ответ: повторяем без картинок и с чуть большей температурой. Суффикс «/no_think» не дописываем:
            # модель отвечала им самим, и клиенту уходило «/no_think» (think=False и так задан).
            retry = dict(payload)
            msgs = [dict(m) for m in payload.get("messages") or []]
            if msgs and msgs[-1].get("role") == "user":
                msgs[-1].pop("images", None)
            retry["messages"] = msgs
            retry["think"] = False
            retry["options"] = dict(payload.get("options") or {}, temperature=0.95)
            try:
                data2 = _post(retry)
                if isinstance(data2, dict):
                    text = message_text((data2.get("message") or {}) if isinstance(data2.get("message"), dict) else {})
                    if text:
                        data = data2
            except HttpError:
                pass
        if not text:
            raise LLMUnavailable("Ollama returned an empty message")
        self.last_provider = "ollama"
        self.last_ok = True
        self.last_error = ""
        return LLMResult(text=text, provider="ollama", model=str(data.get("model") or self.ollama_model))

    def _xai_chat(
        self,
        messages: list[dict[str, Any]],
        system: str,
        images: list[dict[str, str]] | None = None,
    ) -> LLMResult:
        payload_messages: list[dict[str, Any]] = []
        if system:
            payload_messages.append({"role": "system", "content": system})
        payload_messages.extend(_with_images(messages, images))
        payload = {
            "model": self.xai_model,
            "messages": payload_messages,
            "temperature": 0.7,
            "max_tokens": 200 if images else 160,
        }
        url = urljoin(self.xai_url + "/", "chat/completions")
        headers = {"Authorization": f"Bearer {self.xai_api_key}"}
        try:
            data = http_json(
                "POST",
                url,
                payload,
                headers=headers,
                timeout=min(self.timeout, 90),
                retries=2,
                sleeper=self._sleep,
            )
        except HttpError as exc:
            if exc.status in {401, 402, 403}:
                self._xai_dead_until = time.time() + 6 * 3600
            raise LLMUnavailable(f"xAI HTTP {exc.status}: {exc.body[:240]}") from exc
        if not isinstance(data, dict):
            raise LLMUnavailable("xAI returned a non-object")
        choices = data.get("choices") or []
        text = ""
        if choices:
            text = ((choices[0].get("message") or {}).get("content") or "").strip()
        if not text:
            raise LLMUnavailable("xAI returned an empty message")
        self.last_provider = "xai"
        self.last_ok = True
        self.last_error = ""
        return LLMResult(text=text, provider="xai", model=str(data.get("model") or self.xai_model), used_fallback=False)

    def transcribe(self, raw: bytes, filename: str = "voice.ogg", mime: str = "audio/ogg") -> str:
        if not raw:
            return ""
        from .media import transcribe_local

        local = transcribe_local(raw, filename=filename)
        if local:
            return local
        if not self.voice_cloud or not self.xai_api_key:
            return ""
        headers = {"Authorization": f"Bearer {self.xai_api_key}"}
        url = urljoin(self.xai_url + "/", "audio/transcriptions")
        for model in ("whisper-1", "grok-2-latest", self.xai_model):
            try:
                data = http_multipart(
                    url,
                    {"model": model, "language": "ru"},
                    [("file", filename, mime or "application/octet-stream", raw)],
                    timeout=min(self.timeout, 90),
                    headers=headers,
                )
            except Exception:
                continue
            if isinstance(data, dict):
                text = str(data.get("text") or "").strip()
                if text:
                    return text
        return ""