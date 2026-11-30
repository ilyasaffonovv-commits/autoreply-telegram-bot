from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from autoreply.rate_limit import RateLimiter
from autoreply.splitter import split_message
from autoreply.storage import Store


class SplitterTests(unittest.TestCase):
    def test_short(self):
        self.assertEqual(split_message("hello"), ["hello"])

    def test_empty(self):
        self.assertEqual(split_message(""), [])
        self.assertEqual(split_message(None), [])  # type: ignore

    def test_hard_split(self):
        text = "a" * 5000
        parts = split_message(text, limit=4096)
        self.assertGreaterEqual(len(parts), 2)
        self.assertEqual("".join(parts), text)
        self.assertTrue(all(len(p) <= 4096 for p in parts))

    def test_prefers_paragraph(self):
        text = ("para1\n\n" + ("b" * 100) + "\n\n" + ("c" * 50))
        parts = split_message(text, limit=120)
        self.assertGreaterEqual(len(parts), 2)
        self.assertTrue(all(len(p) <= 120 for p in parts))


class RateLimitTests(unittest.TestCase):
    def test_per_chat_spacing(self):
        clock = {"t": 0.0}
        slept: list[float] = []

        def now():
            return clock["t"]

        def sleep(dt):
            slept.append(dt)
            clock["t"] += dt

        lim = RateLimiter(per_chat_min_interval=1.0, global_per_sec=10000, sleeper=sleep, clock=now)
        lim.wait_for(1)
        lim.wait_for(1)
        self.assertGreaterEqual(sum(slept), 0.99)
        slept.clear()
        lim.wait_for(2)
        self.assertLess(sum(slept), 0.05)

    def test_429_cooldown(self):
        clock = {"t": 10.0}
        slept: list[float] = []

        def now():
            return clock["t"]

        def sleep(dt):
            slept.append(dt)
            clock["t"] += dt

        lim = RateLimiter(per_chat_min_interval=0, global_per_sec=1000, sleeper=sleep, clock=now)
        lim.record_429(3)
        lim.wait_for(9)
        self.assertGreaterEqual(sum(slept), 2.99)


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "t.db")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_separate_chats(self):
        self.store.ensure_chat(1, "private", "a", "smart")
        self.store.ensure_chat(2, "group", "b", "smart")
        self.store.add_message(1, "user", "hello-1", limit=10)
        self.store.add_message(2, "user", "hello-2", limit=10)
        h1 = self.store.history(1)
        h2 = self.store.history(2)
        self.assertEqual([m["content"] for m in h1], ["hello-1"])
        self.assertEqual([m["content"] for m in h2], ["hello-2"])

    def test_limit_trim(self):
        self.store.ensure_chat(1, "private", "a", "smart")
        for i in range(8):
            self.store.add_message(1, "user", f"m{i}", limit=5)
        hist = self.store.history(1, 50)
        self.assertEqual(len(hist), 5)
        self.assertEqual(hist[0]["content"], "m3")

    def test_clear(self):
        self.store.ensure_chat(1, "private", "a", "smart")
        self.store.ensure_chat(2, "private", "b", "smart")
        self.store.add_message(1, "user", "keep-me-not", limit=10)
        self.store.add_message(2, "user", "keep", limit=10)
        n = self.store.clear_memory(1)
        self.assertEqual(n, 1)
        self.assertEqual(self.store.memory_count(1), 0)
        self.assertEqual(self.store.memory_count(2), 1)

    def test_restart_persists_settings(self):
        self.store.set_owner_id(42)
        self.store.set_setting("ollama_model", "qwen2.5:0.5b")
        path = self.store.path
        self.store.close()
        store2 = Store(path)
        self.assertEqual(store2.get_owner_id(), 42)
        self.assertEqual(store2.get_setting("ollama_model"), "qwen2.5:0.5b")
        store2.close()

    def test_duplicate_updates(self):
        self.assertFalse(self.store.seen_update(7))
        self.assertTrue(self.store.seen_update(7))
        self.assertFalse(self.store.seen_update(8))


if __name__ == "__main__":
    unittest.main()
