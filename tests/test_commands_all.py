from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from bot import COMMANDS
from autoreply.storage import Store

from tests.fakes import FakeLLM, FakeTelegram, user_msg
from tests.test_business import make_engine


class AllOwnerCommands(unittest.TestCase):
    def test_registered_commands_do_not_crash(self):
        store = Store(Path(tempfile.mkdtemp()) / "c.db")
        tg, llm = FakeTelegram(), FakeLLM("ок")
        eng = make_engine(store, tg, llm, owner_id=1)
        names = [c["command"] for c in COMMANDS]
        self.assertGreaterEqual(len(names), 10)
        for i, name in enumerate(names):
            r = eng.handle_update(user_msg(f"/{name}", chat_id=1, user_id=1, message_id=400 + i))
            self.assertTrue(str(r.get("action", "")).startswith("command"), r)
            sent = [s["text"] for s in tg.sent if s.get("chat_id") == 1 and "text" in s]
            self.assertTrue(sent, name)
            self.assertNotIn("traceback", sent[-1].lower())
            self.assertNotIn("AAHYU", sent[-1])


if __name__ == "__main__":
    unittest.main()
