from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from autoreply.twin.conversation_state import ConversationState
from autoreply.twin.context_builder import build_context
from autoreply.twin.retrieval import ExampleRetriever, intent_tag
from autoreply.twin.decision import decide
from autoreply.twin.modes import resolve_action
from autoreply.twin.store import TwinStore
from autoreply.twin.runtime import TwinRuntime
from autoreply.twin.global_profile import GlobalProfile
from autoreply.twin.contact_profile import ContactProfile
from tests.fakes import FakeLLM


class ConvState(unittest.TestCase):
    def test_question_opens_and_owner_answer_closes(self):
        st = ConversationState()
        st.update_incoming("ты сегодня дома?", 1000.0)
        self.assertEqual(st.who_wrote_last, "them")
        self.assertEqual(st.who_expects_reply, "owner")
        self.assertTrue(st.open_questions)
        st.update_owner("да дома", 1005.0)
        self.assertEqual(st.who_wrote_last, "owner")
        self.assertEqual(st.open_questions, [])
        self.assertTrue(st.answered_questions)

    def test_closer_marks_finished(self):
        st = ConversationState()
        st.update_owner("ну лан давай", 1.0)
        st.update_incoming("ок пока", 2.0)
        self.assertFalse(st.active)

    def test_topic_and_plan_tracking(self):
        st = ConversationState()
        st.update_incoming("го катку вечером в доту", 1.0)
        self.assertEqual(st.current_topic, "дота")
        self.assertTrue(st.pending_plans)

    def test_roundtrip(self):
        st = ConversationState(chat_id=5, contact_key="x")
        st.update_incoming("что делаешь?", 1.0)
        again = ConversationState.from_json(st.to_json())
        self.assertEqual(again.chat_id, 5)
        self.assertEqual(again.open_questions, st.open_questions)


class ContextBuilder(unittest.TestCase):
    def test_window_grows_when_plans_pending(self):
        hist = [{"role": ("user" if i % 2 else "assistant"), "content": f"m{i}"} for i in range(20)]
        st = ConversationState()
        st.pending_plans = ["го завтра"]
        st.last_event_ts = time.time()
        bc = build_context("ну что", hist, state=st)
        self.assertGreaterEqual(len(bc.recent), 12)

    def test_media_tags_and_reply_target(self):
        bc = build_context("[фото] смотри", [], reply_target="ты где")
        self.assertIn("фото", bc.media_tags)
        self.assertIn("ты где", bc.prompt_block())

    def test_retrieval_feeds_context(self):
        r = ExampleRetriever()
        r.add("ты дома?", "да дома", contact_key="a")
        r.add("го катку", "ща гляну", contact_key="a")
        bc = build_context("ты сейчас дома?", [], retriever=r, contact_key="a")
        self.assertTrue(bc.retrieved)
        self.assertEqual(bc.retrieved[0].reply, "да дома")


class Intent(unittest.TestCase):
    def test_tags(self):
        self.assertEqual(intent_tag("привет как дела"), "greeting")
        self.assertEqual(intent_tag("го катку"), "invite")
        self.assertEqual(intent_tag("ты дома?"), "question")
        self.assertEqual(intent_tag("ок"), "ack")
        self.assertEqual(intent_tag("ахахах"), "laugh")
        self.assertEqual(intent_tag("просто вот такие дела"), "statement")

    def test_same_tag_boosts_ranking(self):
        r = ExampleRetriever()
        r.add("го погнали в доту", "ща гляну")          # invite
        r.add("расскажи про свою машину подробно", "ну обычная")  # statement
        hits = r.search("го катку вечером", k=1)
        self.assertEqual(hits[0].reply, "ща гляну")


class DecisionSignals(unittest.TestCase):
    def test_finished_conversation_ignored(self):
        d = decide("ага", owner_wrote_last=True, conversation_finished=True)
        self.assertIn(d.action, {"IGNORE", "WAIT"})

    def test_open_question_forces_reply(self):
        d = decide("ну че там", owner_wrote_last=True, has_open_question=True)
        self.assertEqual(d.action, "REPLY")


class AutoGate(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.twin = TwinStore(self.tmp / "t.db")

    def tearDown(self):
        self.twin.close()

    def test_auto_send_blocked_without_live_send(self):
        sent = []

        class TG:
            def send_message(self, chat_id, text, business_connection_id=None):
                sent.append(text)

        rt = TwinRuntime(
            self.twin, FakeLLM("да\nдома"), global_profile=GlobalProfile(samples=10),
            async_predict=False, live_send=False, telegram=TG(),
            predict_modes=("SHADOW", "DRAFT", "SMART", "AUTO"),
        )
        self.twin.set_mode("bob", "AUTO")
        rt.observe_incoming(300, {"id": 300, "first_name": "Bob"}, "ты дома?", [])
        self.assertEqual(sent, [])   # nothing sent — live_send is off
        self.assertTrue(self.twin.shadow_rows(5, resolved_only=False))

    def test_auto_send_works_with_live_send_and_no_pause(self):
        sent = []

        class TG:
            def send_message(self, chat_id, text, business_connection_id=None):
                sent.append(text)

        rt = TwinRuntime(
            self.twin, FakeLLM("да\nдома"), global_profile=GlobalProfile(samples=10),
            async_predict=False, live_send=True, telegram=TG(),
            predict_modes=("SHADOW", "DRAFT", "SMART", "AUTO"),
        )
        self.twin.set_mode("bob", "AUTO")
        rt.observe_incoming(300, {"id": 300, "first_name": "Bob"}, "ты дома?", [])
        self.assertTrue(sent)
        # global pause blocks it
        sent.clear()
        self.twin.set_global_pause(True)
        rt.observe_incoming(300, {"id": 300, "first_name": "Bob"}, "а сейчас?", [])
        self.assertEqual(sent, [])

    def test_smart_wait_never_sends(self):
        outcome = resolve_action("SMART", global_pause=False, decision="WAIT")
        self.assertEqual(outcome, "none")


class BurstMerge(unittest.TestCase):
    def test_burst_updates_not_duplicates(self):
        tmp = Path(tempfile.mkdtemp())
        twin = TwinStore(tmp / "t.db")
        rt = TwinRuntime(twin, FakeLLM("ага"), global_profile=GlobalProfile(samples=10), async_predict=False,
                         predict_modes=("SHADOW",))
        twin.set_mode("kate", "SHADOW")
        rt.observe_incoming(400, {"id": 400, "first_name": "Kate"}, "слушай", [])
        rt.observe_incoming(400, {"id": 400, "first_name": "Kate"}, "ты дома?", [])
        rows = twin.shadow_rows(10, resolved_only=False)
        self.assertEqual(len(rows), 1)
        self.assertIn("дома", rows[0]["incoming"])
        twin.close()


class Reliability(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.twin = TwinStore(self.tmp / "t.db")
        self.rt = TwinRuntime(self.twin, FakeLLM("ага\nнорм"), global_profile=GlobalProfile(samples=10),
                              async_predict=False, predict_modes=("SHADOW",))
        self.twin.set_mode("sam", "SHADOW")

    def tearDown(self):
        self.twin.close()

    def test_malformed_sender_and_empty_text(self):
        self.assertIsNone(self.rt.observe_incoming(1, {}, "", []))
        self.rt.observe_incoming(1, None, "ты дома?", [])  # sender None must not raise

    def test_stale_prediction_swept_to_ignore(self):
        sid = self.twin.record_prediction("старое", "ответ", contact_key="sam", pred_action="REPLY")
        # backdate it
        self.twin.conn.execute("UPDATE twin_shadow SET created_at=? WHERE id=?", (time.time() - 4000, sid))
        self.rt.sweep()
        row = self.twin.shadow_rows(5, resolved_only=True)[0]
        self.assertEqual(row["real_action"], "IGNORE")

    def test_provider_timeout_records_error_not_crash(self):
        class SlowLLM:
            llm_primary = "local"
            def generate(self, *a, **k):
                raise TimeoutError("read timed out")
        self.rt.llm = SlowLLM()
        res = self.rt.observe_incoming(2, {"id": 2, "first_name": "Sam"}, "ты дома?", [])
        self.assertIsNotNone(res)
        rows = self.twin.shadow_rows(5, resolved_only=False)
        self.assertTrue(any(r["intent"] == "provider_error" for r in rows))

    def test_owner_reply_with_no_open_prediction(self):
        self.assertIsNone(self.rt.observe_owner_reply(9, {"id": 9, "first_name": "Sam"}, "привет"))

    def test_takeover_invalidates_inflight_token(self):
        tok = self.rt._new_gen_token(5)
        self.rt.cancel(5)
        self.assertFalse(self.rt._token_current(5, tok))


if __name__ == "__main__":
    unittest.main()
