from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from autoreply.storage import Store

from tests.fakes import FakeLLM, FakeTelegram, business_msg, user_msg
from tests.test_business import make_engine


class FlowRaceTests(unittest.TestCase):
    def test_global_off_during_delay_does_not_send(self):
        store = Store(Path(tempfile.mkdtemp()) / "r.db")
        tg, llm = FakeTelegram(), FakeLLM("поздно")
        eng = make_engine(store, tg, llm, delay=0.25)
        eng.handle_update(business_msg("вопрос", chat_id=81, user_id=81, message_id=1))
        eng.set_global_auto(False)
        time.sleep(0.45)
        biz = [s for s in tg.sent if s.get("chat_id") == 81]
        self.assertEqual(biz, [])

    def test_pause_during_delay_does_not_send(self):
        store = Store(Path(tempfile.mkdtemp()) / "p.db")
        tg, llm = FakeTelegram(), FakeLLM("поздно")
        eng = make_engine(store, tg, llm, delay=0.25, owner_id=1)
        eng.handle_update(business_msg("вопрос", chat_id=82, user_id=82, message_id=1))
        eng.handle_update(user_msg("/pause 82", chat_id=1, user_id=1, message_id=2))
        time.sleep(0.45)
        biz = [s for s in tg.sent if s.get("chat_id") == 82]
        self.assertEqual(biz, [])

    def test_good_chat_id_does_not_take_other_contact(self):
        store = Store(Path(tempfile.mkdtemp()) / "g.db")
        tg, llm = FakeTelegram(), FakeLLM("альфа")
        eng = make_engine(store, tg, llm, owner_id=1, dry_run=True)
        eng.handle_update(business_msg("че как там", chat_id=10, user_id=10, message_id=1))
        llm.text = "бета"
        eng.handle_update(business_msg("ну что нового", chat_id=20, user_id=20, message_id=2))
        eng.handle_update(user_msg("/good 10", chat_id=1, user_id=1, message_id=3))
        goods10 = store.rated_lines("good", 10, 8)
        goods20 = store.rated_lines("good", 20, 8)
        self.assertTrue(any("альфа" in g for g in goods10))
        self.assertFalse(any("бета" in g for g in goods10))
        self.assertFalse(goods20)


if __name__ == "__main__":
    unittest.main()
