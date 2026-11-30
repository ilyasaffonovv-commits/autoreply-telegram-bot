from __future__ import annotations

import threading
import time
from typing import Callable


class RateLimiter:
    """Per-chat spacing plus a global token bucket. Telegram 429 sets a cooldown."""

    def __init__(
        self,
        per_chat_min_interval: float = 1.05,
        global_per_sec: float = 25.0,
        sleeper: Callable[[float], None] | None = None,
        clock: Callable[[], float] | None = None,
    ):
        self.per_chat_min_interval = float(per_chat_min_interval)
        self.global_per_sec = float(global_per_sec)
        self._sleep = sleeper or time.sleep
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._last_chat: dict[int, float] = {}
        self._global_next = 0.0
        self._cooldown_until = 0.0

    def record_429(self, retry_after: float) -> None:
        wait = max(0.0, float(retry_after))
        with self._lock:
            self._cooldown_until = max(self._cooldown_until, self._clock() + wait)

    def wait_for(self, chat_id: int) -> float:
        """Block until a send to chat_id is allowed. Returns seconds slept."""
        slept = 0.0
        while True:
            delay = 0.0
            with self._lock:
                now = self._clock()
                delay = max(0.0, self._cooldown_until - now)
                last = self._last_chat.get(chat_id, 0.0)
                delay = max(delay, last + self.per_chat_min_interval - now)
                delay = max(delay, self._global_next - now)
                if delay <= 0:
                    now = self._clock()
                    self._last_chat[chat_id] = now
                    if len(self._last_chat) > 400:
                        cutoff = now - 3600
                        self._last_chat = {k: v for k, v in self._last_chat.items() if v >= cutoff}
                    gap = 1.0 / max(self.global_per_sec, 0.1)
                    self._global_next = now + gap
                    return slept
            self._sleep(delay)
            slept += delay
