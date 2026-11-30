from __future__ import annotations

import tempfile
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
from pathlib import Path

from autoreply.config import Config
from autoreply.engine import BotEngine
from autoreply.llm import LLM, LLMUnavailable, clip_system, message_text, strip_think
from autoreply.policy import is_owner, is_privileged
from autoreply.storage import Store
from tests.fakes import FakeLLM, FakeTelegram, business_msg, user_msg


def make_engine(store, telegram=None, llm=None, owner_id=1, dry_run=False):
    cfg = Config(
        telegram_token="t",
        owner_id=owner_id,
        default_group_mode="smart",
        memory_limit=10,
        dry_run=dry_run,
        reply_delay_min=0,
        reply_delay_max=0,
        takeover_pause_sec=300,
    )
    engine = BotEngine(cfg, store, telegram or FakeTelegram(), llm or FakeLLM())
    engine.identify()
    engine.set_dry_run(dry_run)
    store.upsert_connection(
        {
            "id": "bc-1",
            "user": {"id": owner_id, "first_name": "Owner"},
            "user_chat_id": owner_id,
            "is_enabled": True,
            "can_reply": True,
        }
    )
    return engine


class DedupAndBotsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "t.db")
        self.tg = FakeTelegram()
        self.llm = FakeLLM()
        self.engine = make_engine(self.store, self.tg, self.llm)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_duplicate_update_skipped(self):
        upd = business_msg("привет", user_id=200, chat_id=200, message_id=11)
        a = self.engine.handle_update(upd)
        b = self.engine.handle_update(upd)
        self.assertEqual(a["action"], "replied")
        self.assertEqual(b["action"], "duplicate")
        self.assertEqual(len([s for s in self.tg.sent if s.get("business_connection_id") == "bc-1"]), 1)

    def test_other_bot_ignored_in_group(self):
        upd = user_msg("всем привет", chat_id=-100, chat_type="supergroup", is_bot=True, user_id=99)
        result = self.engine.handle_update(upd)
        self.assertEqual(result["action"], "no_trigger")
        self.assertEqual(self.tg.sent, [])

    def test_stranger_cannot_run_owner_commands(self):
        upd = user_msg("/status", chat_id=100, user_id=100, message_id=3)
        r = self.engine.handle_update(upd)
        self.assertEqual(r["action"], "stranger_command")
        blob = " ".join(str(s.get("text") or "") for s in self.tg.sent)
        self.assertNotIn("Ollama", blob)
        self.assertNotIn("DRY RUN", blob)
        owner = user_msg("/status", chat_id=1, user_id=1, message_id=4)
        r2 = self.engine.handle_update(owner)
        self.assertEqual(r2["action"], "command:status")


class MemoryIsolationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "t.db")
        self.tg = FakeTelegram()
        self.llm = FakeLLM("pong")
        self.engine = make_engine(self.store, self.tg, self.llm)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_two_chats_isolated(self):
        self.engine.handle_update(business_msg("один", chat_id=21, user_id=21, message_id=1, conn_id="bc-1"))
        self.engine.handle_update(business_msg("два", chat_id=22, user_id=22, message_id=2, conn_id="bc-1"))
        self.assertEqual([m["content"] for m in self.store.history(21)], ["один", "pong"])
        self.assertEqual([m["content"] for m in self.store.history(22)], ["два", "pong"])

    def test_clear_command(self):
        self.engine.handle_update(business_msg("факт", chat_id=5, user_id=5, message_id=1))
        self.assertGreater(self.store.memory_count(5), 0)
        self.engine.handle_update(user_msg("/clear 5", chat_id=1, user_id=1, message_id=2))
        self.assertEqual(self.store.memory_count(5), 0)


class OwnerAdminTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "t.db")
        self.tg = FakeTelegram()
        self.llm = FakeLLM()
        self.engine = make_engine(self.store, self.tg, self.llm, owner_id=1)
        self.tg.admins[-50] = [{"user": {"id": 7, "is_bot": False}}]

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_owner_commands_rejected_for_others(self):
        r = self.engine.handle_update(
            user_msg("/stats", chat_id=5, user_id=99, message_id=1)
        )
        self.assertEqual(r["action"], "stranger_command")
        blob = " ".join(str(s.get("text") or "") for s in self.tg.sent)
        self.assertNotIn("Чатов", blob)
        self.assertNotIn("Ollama", blob)

    def test_owner_stats(self):
        self.engine.handle_update(user_msg("/stats", chat_id=5, user_id=1, message_id=2))
        self.assertIn("Чатов", self.tg.sent[-1]["text"])

    def test_group_commands_are_owner_only(self):
        # neither a random member nor a group admin steers the bot; they get no answer at all
        for uid, mid in ((99, 3), (7, 4)):
            self.engine.handle_update(
                user_msg("/mode always", chat_id=-50, user_id=uid, chat_type="supergroup", message_id=mid)
            )
        self.assertEqual(self.tg.sent, [])
        self.assertNotEqual((self.store.get_chat(-50) or {}).get("mode"), "always")
        self.engine.handle_update(
            user_msg("/mode always", chat_id=-50, user_id=1, chat_type="supergroup", message_id=5)
        )
        self.assertIn("always", self.tg.sent[-1]["text"])
        self.assertEqual(self.store.get_chat(-50)["mode"], "always")

    def test_owner_can_change_mode_without_admin_list(self):
        self.engine.handle_update(
            user_msg("/mode off", chat_id=-50, user_id=1, chat_type="supergroup", message_id=5)
        )
        self.assertEqual(self.store.get_chat(-50)["mode"], "off")

    def test_first_start_becomes_owner_if_empty(self):
        store = Store(Path(self.tmp.name) / "owner.db")
        tg = FakeTelegram()
        engine = make_engine(store, tg, FakeLLM(), owner_id=0)
        engine.handle_update(user_msg("/start", user_id=777, message_id=1))
        self.assertEqual(store.get_owner_id(), 777)
        self.assertTrue(is_owner(777, store.get_owner_id()))
        store.close()

    def test_privilege_helpers(self):
        self.assertTrue(is_privileged(1, 1, []))
        self.assertTrue(is_privileged(8, 1, [8]))
        self.assertFalse(is_privileged(9, 1, [8]))


class RecoveryAndOllamaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "t.db")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_ollama_unavailable_sends_notice(self):
        tg = FakeTelegram()
        engine = make_engine(self.store, tg, FakeLLM(fail=True))
        result = engine.handle_update(business_msg("привет", user_id=9, chat_id=9, message_id=1))
        self.assertEqual(result["action"], "llm_unavailable")
        self.assertTrue(any("недоступ" in s["text"].lower() or "unavailable" in s["text"].lower() for s in tg.sent))
        self.assertFalse(any(s.get("business_connection_id") == "bc-1" for s in tg.sent))

    def test_handler_recovers_after_send_error(self):
        tg = FakeTelegram()
        llm = FakeLLM()
        engine = make_engine(self.store, tg, llm)
        tg.raise_on_send = True
        r1 = engine.handle_update(business_msg("раз", user_id=9, chat_id=9, message_id=1))
        self.assertEqual(r1["action"], "error")
        tg.raise_on_send = False
        r2 = engine.handle_update(business_msg("два", user_id=9, chat_id=9, message_id=2))
        self.assertEqual(r2["action"], "replied")

    def test_live_ollama_down_raises(self):
        llm = LLM("http://127.0.0.1:9", "qwen2.5", timeout=1, xai_fallback=False)
        with self.assertRaises(LLMUnavailable):
            llm.generate([{"role": "user", "content": "hi"}], "sys")

    def test_xai_fallback_from_mock(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                self.rfile.read(length)
                body = json.dumps({
                    "model": "grok-4.5",
                    "choices": [{"message": {"role": "assistant", "content": "fallback-ok"}}],
                }).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        port = httpd.server_address[1]
        llm = LLM(
            "http://127.0.0.1:9",
            "qwen2.5",
            timeout=2,
            xai_fallback=True,
            xai_url=f"http://127.0.0.1:{port}",
            xai_api_key="k",
            llm_primary="grok",
        )
        result = llm.generate([{"role": "user", "content": "hi"}], "sys")
        httpd.shutdown()
        self.assertEqual(result.text, "fallback-ok")
        self.assertEqual(result.provider, "xai")

    def test_local_primary_uses_ollama_when_up(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return

            def do_GET(self):
                body = json.dumps({"models": [{"name": "qwen3.5:4b"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                self.rfile.read(length)
                body = json.dumps({
                    "model": "qwen3.5:4b",
                    "message": {"role": "assistant", "content": "локал ок"},
                }).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        port = httpd.server_address[1]
        llm = LLM(
            f"http://127.0.0.1:{port}",
            "qwen3.5:4b",
            timeout=2,
            xai_fallback=True,
            xai_url="http://127.0.0.1:9",
            xai_api_key="k",
            llm_primary="local",
        )
        result = llm.generate([{"role": "user", "content": "hi"}], "sys")
        httpd.shutdown()
        self.assertEqual(result.provider, "ollama")
        self.assertEqual(result.text, "локал ок")

    def test_pick_prefers_qwen35(self):
        llm = LLM("http://127.0.0.1:9", "missing", timeout=1, xai_fallback=False)
        self.assertEqual(llm.pick_model(["llama3", "qwen3.5:4b"]), "qwen3.5:4b")

    def test_clip_system_keeps_tail_lock(self):
        text = ("голова " * 200) + "КОНЕЦ ВАЖНЕЕ" + (" хвост" * 20)
        out = clip_system(text, 1800, 700)
        self.assertLessEqual(len(out), 1810)
        self.assertIn("КОНЕЦ ВАЖНЕЕ", out)
        self.assertIn("голова", out)

    def test_strip_think_block(self):
        self.assertEqual(strip_think("<think>долго думаю</think>\nну здарова"), "ну здарова")

    def test_message_text_list_and_think(self):
        self.assertEqual(
            message_text({"content": [{"type": "text", "text": "<think>x</think>привет"}]}),
            "привет",
        )

    def test_group_smart_idle_does_not_reply(self):
        tg = FakeTelegram()
        engine = make_engine(self.store, tg, FakeLLM())
        result = engine.handle_update(
            user_msg("сегодня отличная погода кстати", chat_id=-9, chat_type="supergroup", user_id=4, message_id=1)
        )
        self.assertEqual(result["action"], "no_trigger")

    def test_group_smart_question_replies(self):
        tg = FakeTelegram()
        engine = make_engine(self.store, tg, FakeLLM("да"))
        result = engine.handle_update(
            user_msg("Как установить Python?", chat_id=-9, chat_type="supergroup", user_id=4, message_id=3)
        )
        self.assertEqual(result["action"], "replied")

    def test_bot_dm_from_stranger_is_service_notice(self):
        tg = FakeTelegram()
        llm = FakeLLM()
        engine = make_engine(self.store, tg, llm)
        result = engine.handle_update(user_msg("привет", chat_id=99, user_id=99, message_id=1))
        self.assertEqual(result["action"], "service_notice")
        self.assertEqual(llm.calls, [])


if __name__ == "__main__":
    unittest.main()
