from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from autoreply.httputil import http_bytes
from autoreply.storage import Store
from autoreply.tools import gather_tools, host_is_public, needs_web

from tests.fakes import FakeLLM, FakeTelegram, business_msg, user_msg
from tests.test_business import make_engine


class CompactionTests(unittest.TestCase):
    def test_old_lines_go_to_summary(self):
        db = Path(tempfile.mkdtemp()) / "c.db"
        s = Store(db)
        s.ensure_chat(1, "private", "A", "always")
        for i in range(20):
            s.add_message(1, "user", f"old-{i}", limit=8)
        self.assertEqual(s.memory_count(1), 8)
        row = s.get_chat(1)
        self.assertTrue(row.get("summary"))
        self.assertIn("old-0", row["summary"])
        hist = " ".join(m["content"] for m in s.history(1, 8))
        self.assertNotIn("old-0", hist)
        self.assertIn("old-19", hist)

    def test_sqlite_integrity(self):
        db = Path(tempfile.mkdtemp()) / "i.db"
        s = Store(db)
        s.ensure_chat(2, "private", "B", "always")
        s.add_message(2, "user", "hi")
        s.close()
        con = sqlite3.connect(db)
        row = con.execute("PRAGMA integrity_check").fetchone()
        con.close()
        self.assertEqual(row[0], "ok")


class AmbiguousWebTests(unittest.TestCase):
    def test_ambiguous_needs_web(self):
        for text in (
            "че там с долларом",
            "а он кто вообще",
            "видел че произошло?",
            "что за тип?",
            "че по курсу",
        ):
            with self.subTest(text=text):
                self.assertTrue(needs_web(text), text)

    def test_factual_questions_about_media_and_places_need_web(self):
        for text in (
            "из какого это фильма",
            "что за песня играет",
            "когда выйдет новый сезон",
            "где находится ближайший мегамолл",
            "до скольки работает аптека",
        ):
            with self.subTest(text=text):
                self.assertTrue(needs_web(text), text)

    def test_still_skips_smalltalk(self):
        for text in ("че как", "ну ладно", "я спать"):
            self.assertFalse(needs_web(text), text)


class LiveNetOptional(unittest.TestCase):
    def test_example_dot_com(self):
        try:
            raw = http_bytes("https://example.com/", timeout=8, retries=1)
        except Exception as exc:
            self.skipTest(f"network: {exc}")
        self.assertIn(b"Example", raw)

    def test_wiki_pushkin_if_up(self):
        from autoreply.tools import gather_tools

        tool = gather_tools("кто такой пушкин")
        if "empty" in tool["used"] and "Пушкин" not in tool["block"]:
            self.skipTest("wiki/ddg empty in this environment")
        self.assertTrue(tool["block"])


class SecurityAndCommands(unittest.TestCase):
    def test_ssrf_localhost_skipped(self):
        self.assertFalse(host_is_public("127.0.0.1"))
        self.assertFalse(host_is_public("localhost"))
        self.assertFalse(host_is_public("10.0.0.1"))
        self.assertFalse(host_is_public("169.254.169.254"))
        tool = gather_tools("глянь http://127.0.0.1/secret")
        self.assertNotIn("url", tool["used"])

    def test_clear_and_who_survive_logic(self):
        db = Path(tempfile.mkdtemp()) / "w.db"
        store = Store(db)
        tg, llm = FakeTelegram(), FakeLLM("ок")
        eng = make_engine(store, tg, llm, owner_id=1)
        eng.handle_update(business_msg("секрет", chat_id=70, user_id=70, message_id=1))
        self.assertTrue(store.memory_count(70))
        eng.handle_update(user_msg("/clear 70", chat_id=1, user_id=1, message_id=2))
        self.assertEqual(store.memory_count(70), 0)
        eng.handle_update(user_msg("/who gf 70", chat_id=1, user_id=1, message_id=3))
        store.close()
        b = Store(db)
        row = b.get_chat(70)
        self.assertEqual(row.get("gender"), "female")
        self.assertEqual(row.get("tone"), "close")

    def test_takeover_cancels_pending(self):
        db = Path(tempfile.mkdtemp()) / "t.db"
        store = Store(db)
        tg, llm = FakeTelegram(), FakeLLM("поздно")
        eng = make_engine(store, tg, llm, delay=0.35)
        eng.handle_update(business_msg("вопрос", chat_id=80, user_id=80, message_id=1))
        import time

        time.sleep(0.05)
        eng.handle_update(
            business_msg("я сам", chat_id=80, user_id=1, message_id=2, from_owner=True)
        )
        time.sleep(0.45)
        biz = [s for s in tg.sent if s.get("chat_id") == 80]
        self.assertEqual(biz, [])

    def test_edited_business_skipped(self):
        db = Path(tempfile.mkdtemp()) / "e.db"
        store = Store(db)
        tg, llm = FakeTelegram(), FakeLLM("ок")
        eng = make_engine(store, tg, llm)
        r = eng.handle_update({"update_id": 9, "edited_business_message": {"text": "x"}})
        self.assertEqual(r["action"], "skip_edited")

    def test_snapshot_has_no_token(self):
        db = Path(tempfile.mkdtemp()) / "p.db"
        store = Store(db)
        tg, llm = FakeTelegram(), FakeLLM("ок")
        eng = make_engine(store, tg, llm)
        raw = json.dumps(eng.snapshot())
        self.assertNotIn("AAHYU", raw)
        self.assertNotIn("telegram_token", raw)

    def test_clone_reply_flagged(self):
        from autoreply.critic import critic_issues

        issues = critic_issues("ну ок", recent=["ну ок"])
        self.assertIn("clone", issues)

    def test_good_from_owner_dm_uses_contact_draft(self):
        db = Path(tempfile.mkdtemp()) / "g2.db"
        store = Store(db)
        tg, llm = FakeTelegram(), FakeLLM("ну похуй вообще")
        eng = make_engine(store, tg, llm, owner_id=1, dry_run=True)
        eng.handle_update(
            business_msg("че как", chat_id=77, user_id=77, message_id=1, first_name="Алина")
        )
        r = eng.handle_update(user_msg("/good", chat_id=1, user_id=1, message_id=2))
        self.assertTrue(str(r.get("action")).startswith("command"))
        goods = store.rated_lines("good", 77, 4)
        self.assertTrue(goods)
        self.assertIn("похуй", goods[0].lower())


if __name__ == "__main__":
    unittest.main()
