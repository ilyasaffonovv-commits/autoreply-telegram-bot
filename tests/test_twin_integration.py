from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from autoreply.config import Config
from autoreply.engine import BotEngine
from autoreply.storage import Store
from autoreply.twin.store import TwinStore
from autoreply.twin.runtime import TwinRuntime
from autoreply.twin.global_profile import GlobalProfile
from autoreply.twin.retrieval import ExampleRetriever
from tests.fakes import FakeLLM, FakeTelegram, business_msg, business_connection_update


def _engine_with_twin(tmp: Path, llm=None):
    store = Store(tmp / "main.db")
    twin_store = TwinStore(tmp / "main.db")  # same file, additive tables
    gp = GlobalProfile(samples=100, avg_len=20, median_len=15, short_share=0.5, one_word_share=0.2, top_slang=["че", "щас"])
    retr = ExampleRetriever()
    retr.add("ты дома?", "да дома", contact_key="alex")
    rt = TwinRuntime(twin_store, llm or FakeLLM("да\nдома щас"), global_profile=gp, retriever=retr, async_predict=False)
    cfg = Config(telegram_token="t", owner_id=1, memory_limit=12, dry_run=True,
                 reply_delay_min=0.0, reply_delay_max=0.0, takeover_pause_sec=300)
    eng = BotEngine(cfg, store, FakeTelegram(), llm or FakeLLM("да\nдома щас"), twin=rt)
    eng.identify()
    eng.set_dry_run(True)
    eng.handle_update(business_connection_update(conn_id="bc-1", user_id=1))
    return eng, store, twin_store, rt


class TwinInEngine(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def test_shadow_prediction_then_resolve(self):
        eng, store, twin, rt = _engine_with_twin(self.tmp)
        twin.set_mode("alex", "SHADOW")
        eng.handle_update(business_msg("ты сегодня дома?", chat_id=200, user_id=200, message_id=1))
        row = twin.open_prediction("alex")
        self.assertIsNotNone(row)
        self.assertEqual(row["pred_action"], "REPLY")
        self.assertTrue(row["prediction"].strip())
        # owner answers for real
        eng.handle_update(business_msg("да дома", chat_id=200, owner_id=1, from_owner=True, message_id=2))
        self.assertIsNone(twin.open_prediction("alex"))
        summ = twin.evaluation_summary()
        self.assertEqual(summ["n"], 1)

    def test_off_mode_no_prediction(self):
        eng, store, twin, rt = _engine_with_twin(self.tmp)
        # default mode is OFF
        eng.handle_update(business_msg("привет", chat_id=201, user_id=201, message_id=10))
        self.assertEqual(len(twin.shadow_rows(50, resolved_only=False)), 0)

    def test_owner_required_topic_records_no_reply_text(self):
        eng, store, twin, rt = _engine_with_twin(self.tmp)
        twin.set_mode("alex", "SHADOW")
        eng.handle_update(business_msg("скинь 3000 на карту", chat_id=200, user_id=200, message_id=20))
        row = twin.open_prediction("alex")
        self.assertIsNotNone(row)
        self.assertEqual(row["pred_action"], "OWNER_REQUIRED")

    def test_duplicate_update_single_prediction(self):
        eng, store, twin, rt = _engine_with_twin(self.tmp)
        twin.set_mode("alex", "SHADOW")
        upd = business_msg("ты дома?", chat_id=200, user_id=200, message_id=30)
        eng.handle_update(upd)
        eng.handle_update(upd)  # same update_id -> deduped by engine
        self.assertEqual(len(twin.shadow_rows(50, resolved_only=False)), 1)

    def test_provider_failure_does_not_crash(self):
        eng, store, twin, rt = _engine_with_twin(self.tmp, llm=FakeLLM("x", fail=True))
        rt.llm = FakeLLM("x", fail=True)
        twin.set_mode("alex", "SHADOW")
        res = eng.handle_update(business_msg("ты дома?", chat_id=200, user_id=200, message_id=40))
        self.assertNotEqual(res.get("action"), "error")
        # prediction generation failed -> no row (or a row without text); must not raise
        rows = twin.shadow_rows(50, resolved_only=False)
        self.assertLessEqual(len(rows), 1)

    def test_panel_reflects_state(self):
        from autoreply.twin import panel
        eng, store, twin, rt = _engine_with_twin(self.tmp)
        twin.set_mode("alex", "DRAFT")
        out = panel.render(twin, "modes")
        self.assertIn("OFF | SHADOW | DRAFT | SMART | AUTO", out)
        st = panel.render(twin, "status", extra={"provider": "Grok x", "live_send": False})
        self.assertIn("LIVE SEND: OFF", st)
        self.assertIn("Grok x", st)

    def test_draft_mode_stores_twin_draft(self):
        eng, store, twin, rt = _engine_with_twin(self.tmp)
        twin.set_mode("alex", "DRAFT")
        eng.handle_update(business_msg("ты дома?", chat_id=200, user_id=200, message_id=77))
        self.assertTrue(twin.recent_twin_drafts(5))

    def test_conversation_state_persists_and_feeds_decision(self):
        eng, store, twin, rt = _engine_with_twin(self.tmp)
        twin.set_mode("alex", "SHADOW")
        eng.handle_update(business_msg("ты дома сегодня?", chat_id=200, user_id=200, message_id=80))
        raw = twin.get_conv_state(200)
        self.assertIsNotNone(raw)
        from autoreply.twin.conversation_state import ConversationState
        st = ConversationState.from_json(raw)
        self.assertEqual(st.who_wrote_last, "them")
        self.assertTrue(st.open_questions)

    def test_owner_takeover_cancels_and_updates_state(self):
        eng, store, twin, rt = _engine_with_twin(self.tmp)
        twin.set_mode("alex", "SHADOW")
        eng.handle_update(business_msg("ты дома?", chat_id=200, user_id=200, message_id=90))
        eng.handle_update(business_msg("да дома", chat_id=200, owner_id=1, from_owner=True, message_id=91))
        from autoreply.twin.conversation_state import ConversationState
        st = ConversationState.from_json(twin.get_conv_state(200))
        self.assertEqual(st.who_wrote_last, "owner")
        self.assertEqual(st.open_questions, [])


if __name__ == "__main__":
    unittest.main()
