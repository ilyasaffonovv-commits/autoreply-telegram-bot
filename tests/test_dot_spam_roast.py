""".спам (capped repeat) and .тролл (friendly teasing) typed by the owner."""
from __future__ import annotations

import random
import tempfile
import time
import unittest
from pathlib import Path

from autoreply.dotcmds import SPAM_DEFAULT, SPAM_MAX, TROLLS, run_dot
from autoreply.storage import Store
from tests.fakes import FakeLLM, FakeTelegram, business_msg
from tests.test_business import make_engine

OWNER = 1
CHAT = 200


class PureTests(unittest.TestCase):
    def test_spam_default_and_explicit_count(self):
        self.assertEqual(run_dot("спам", "привет").repeat, ("привет", SPAM_DEFAULT))
        self.assertEqual(run_dot("spam", "5 привет мир").repeat, ("привет мир", 5))

    def test_spam_count_is_capped_and_at_least_one(self):
        self.assertEqual(run_dot("спам", "999 хей").repeat, ("хей", SPAM_MAX))
        self.assertEqual(run_dot("спам", "0 хей").repeat, ("хей", 1))

    def test_spam_without_text_explains_the_format(self):
        out = run_dot("спам", "")
        self.assertIsNone(out.repeat)
        self.assertIn("Формат", out.owner_note)
        self.assertEqual(run_dot("спам", "3").repeat, ("3", SPAM_DEFAULT))  # a bare number is the text, not a count

    def test_long_text_is_cut(self):
        self.assertLessEqual(len(run_dot("спам", "я" * 5000).repeat[0]), 300)

    def test_roast_uses_the_name_and_is_friendly(self):
        out = run_dot("тролл", "Лёха", random.Random(1))
        self.assertIn("Лёха", out.chat_text)
        self.assertTrue(all("{n}" in line for line in TROLLS))
        banned = ("убь", "сдохн", "урод", "мразь", "тварь", "ненавиж")
        self.assertFalse([line for line in TROLLS if any(b in line.lower() for b in banned)])


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "t.db")
        self.tg = FakeTelegram()
        self.engine = make_engine(self.store, self.tg, FakeLLM("ок"), owner_id=OWNER, dry_run=True)
        self.engine.set_global_auto(False)
        self.engine.DOT_STEP_SEC = 0.0
        self._mid = 3000

    def tearDown(self):
        self.wait_idle()
        self.store.close()
        self.tmp.cleanup()

    def wait_idle(self):
        for _ in range(300):
            with self.engine._dot_lock:
                if not self.engine._dot_busy:
                    return
            time.sleep(0.02)
        self.fail("dot job did not finish")

    def owner_types(self, text):
        self._mid += 1
        return self.engine.handle_update(business_msg(text, from_owner=True, message_id=self._mid))

    def sent_to_chat(self):
        return [s["text"] for s in self.tg.sent if s["chat_id"] == CHAT]

    def test_spam_sends_separate_messages_and_removes_the_command(self):
        r = self.owner_types(".спам 4 ку")
        self.assertEqual(r["action"], "dot:spam")
        self.wait_idle()
        self.assertEqual(self.sent_to_chat(), ["ку"] * 4)
        self.assertEqual(self.tg.deleted_business, [("bc-1", [self._mid])])
        self.assertTrue(all(s["business_connection_id"] == "bc-1" for s in self.tg.sent if s["chat_id"] == CHAT))

    def test_spam_never_exceeds_the_cap(self):
        self.owner_types(".спам 500 ага")
        self.wait_idle()
        self.assertEqual(len(self.sent_to_chat()), SPAM_MAX)

    def test_stop_interrupts_a_running_spam(self):
        self.engine.DOT_STEP_SEC = 0.5
        self.owner_types(".спам 8 жди")
        time.sleep(0.2)
        self.owner_types(".стоп")
        self.wait_idle()
        self.assertLess(len(self.sent_to_chat()), 8)

    def test_a_contact_cannot_trigger_spam_or_roast(self):
        self.engine.handle_update(business_msg(".спам 5 привет", message_id=3500))
        self.engine.handle_update(business_msg(".тролл", message_id=3501))
        self.assertNotIn("привет", self.sent_to_chat())
        self.assertFalse([t for t in self.sent_to_chat() if t.startswith("😈")])

    def test_roast_goes_to_the_chat(self):
        r = self.owner_types(".тролл Макс")
        self.assertEqual(r["action"], "dot:roast")
        out = self.sent_to_chat()
        self.assertEqual(len(out), 1)
        self.assertIn("Макс", out[0])

    def test_spam_text_is_never_logged(self):
        self.owner_types(".спам 2 секретныйтекст")
        self.wait_idle()
        events = self.store.recent_events(50)
        self.assertTrue(events)
        self.assertNotIn("секретныйтекст", " ".join(str(e) for e in events))


if __name__ == "__main__":
    unittest.main()
