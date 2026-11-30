from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from autoreply.business import (
    business_decision,
    connection_can_reply,
    guess_contact_gender,
    infer_spoken_gender,
    is_ai_echo,
    is_bad_reply,
    is_leak_reply,
    is_low_content,
    needs_owner,
)
from autoreply.config import Config
from autoreply.engine import BotEngine
from autoreply.llm import LLM
from autoreply.storage import Store
from autoreply.policy import extract_visual
from autoreply.telegram_api import ALLOWED_UPDATES
from tests.fakes import FakeLLM, FakeTelegram, business_connection_update, business_msg, user_msg


def make_engine(store, telegram=None, llm=None, owner_id=1, dry_run=False, delay=0.0):
    cfg = Config(
        telegram_token="t",
        owner_id=owner_id,
        memory_limit=12,
        dry_run=dry_run,
        reply_delay_min=delay,
        reply_delay_max=delay,
        takeover_pause_sec=300,
    )
    engine = BotEngine(cfg, store, telegram or FakeTelegram(), llm or FakeLLM("ок"))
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


class DecisionUnitTests(unittest.TestCase):
    def test_echo_first(self):
        self.assertEqual(
            business_decision(
                global_auto=True,
                auto_mode="auto",
                excluded=False,
                pause_until=0,
                now=10,
                is_echo=True,
                is_owner_msg=True,
                conn_ok=True,
            ),
            "skip_echo",
        )

    def test_takeover(self):
        self.assertEqual(
            business_decision(
                global_auto=True,
                auto_mode="auto",
                excluded=False,
                pause_until=0,
                now=10,
                is_echo=False,
                is_owner_msg=True,
                conn_ok=True,
            ),
            "takeover",
        )

    def test_needs_owner_money(self):
        self.assertTrue(needs_owner("скинь реквизиты для оплаты"))
        self.assertTrue(needs_owner("confirm the payment please"))
        self.assertFalse(needs_owner("привет, как дела"))

    def test_connection_can_reply_int_flags(self):
        self.assertTrue(connection_can_reply({"is_enabled": 1, "can_reply": 1}))
        self.assertFalse(connection_can_reply({"is_enabled": 0, "can_reply": 1}))
        self.assertFalse(connection_can_reply({"is_enabled": 1, "can_reply": 0}))

    def test_is_ai_echo(self):
        self.assertTrue(is_ai_echo({"sender_business_bot": {"id": 1}, "from": {"id": 9}}, 7))
        self.assertTrue(is_ai_echo({"from": {"id": 7}}, 7))
        self.assertFalse(is_ai_echo({"from": {"id": 9}}, 7))

    def test_low_content_emoji(self):
        self.assertTrue(is_low_content("😁"))
        self.assertTrue(is_low_content("😂😂"))
        self.assertFalse(is_low_content("че там"))
        self.assertFalse(is_low_content("ок"))
        self.assertFalse(is_low_content("5"))
        self.assertFalse(is_low_content("??"))
        self.assertFalse(is_low_content("С?"))
        self.assertFalse(is_low_content("М"))

    def test_bad_reply_filter(self):
        self.assertTrue(is_bad_reply("дай мне больше текста, чтобы я мог помочь вам."))
        self.assertTrue(is_bad_reply("😉😊👍💖❤️👋🥰😌🤗🌈spiracy"))
        self.assertFalse(is_bad_reply("лол ну ок, понял"))

    def test_leak_reply_filter(self):
        self.assertTrue(is_leak_reply("а, ну то приветствие само пришло, я ж не вручную слал"))
        self.assertTrue(is_bad_reply("а, ну то приветствие само пришло, я ж не вручную слал"))
        self.assertFalse(is_leak_reply("ну да, классика"))

    def test_allowed_updates_include_business(self):
        self.assertIn("business_connection", ALLOWED_UPDATES)
        self.assertIn("business_message", ALLOWED_UPDATES)

    def test_extract_visual_photo(self):
        vis = extract_visual({"photo": [{"file_id": "a", "width": 10}, {"file_id": "b", "width": 800}]})
        self.assertEqual(vis["kind"], "photo")
        self.assertEqual(vis["file_id"], "b")

    def test_guess_gender(self):
        self.assertEqual(guess_contact_gender("Алина", "missangelssa"), "female")
        self.assertEqual(guess_contact_gender("Андрей", "VOK3_DT"), "male")
        self.assertEqual(guess_contact_gender("владелец", "x"), "male")
        self.assertEqual(guess_contact_gender("Am3", "am3"), "unknown")
        self.assertEqual(infer_spoken_gender("да", "ты девочка?"), "female")
        self.assertEqual(infer_spoken_gender("я девушка"), "female")


class PickModelTests(unittest.TestCase):
    def test_prefers_qwen3_8b_if_present(self):
        llm = LLM("http://127.0.0.1:9", "missing", timeout=1, xai_fallback=False)
        self.assertEqual(llm.pick_model(["qwen2.5:0.5b", "qwen3:8b"]), "qwen3:8b")

    def test_keeps_configured_if_installed(self):
        llm = LLM("http://127.0.0.1:9", "qwen2.5:0.5b", timeout=1, xai_fallback=False)
        self.assertEqual(llm.pick_model(["llama3", "qwen2.5:0.5b"]), "qwen2.5:0.5b")


class BusinessEngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "t.db")
        self.tg = FakeTelegram()
        self.llm = FakeLLM("живой ответ")
        self.engine = make_engine(self.store, self.tg, self.llm)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def _contact_sends(self, text, chat_id=200, user_id=200, message_id=1, **kwargs):
        return self.engine.handle_update(
            business_msg(text, chat_id=chat_id, user_id=user_id, message_id=message_id, **kwargs)
        )

    def test_hot_dialog_gets_a_shorter_pause(self):
        self.engine.cfg.reply_delay_min, self.engine.cfg.reply_delay_max = 2.0, 6.5
        self._contact_sends("привет", chat_id=210, user_id=210)
        self.assertFalse(self.engine._dialog_is_hot(210))
        self.store.touch_bot_reply(210)
        self.assertTrue(self.engine._dialog_is_hot(210))
        for _ in range(40):
            self.assertLessEqual(self.engine._delay_sec(hot=True), 2.0)
            self.assertGreaterEqual(self.engine._delay_sec(hot=False), 2.0)
        self.store.conn.execute("UPDATE chats SET last_bot_ts=? WHERE chat_id=210", (time.time() - 600,))
        self.assertFalse(self.engine._dialog_is_hot(210))

    def test_connection_saved(self):
        result = self.engine.handle_update(business_connection_update(conn_id="bc-9", user_id=1))
        self.assertEqual(result["action"], "connection_on")
        row = self.store.get_connection("bc-9")
        self.assertTrue(row)
        self.assertEqual(row["user_id"], 1)
        self.assertTrue(row["is_enabled"])

    def test_business_reply_uses_connection_id(self):
        result = self._contact_sends("привет")
        self.assertEqual(result["action"], "replied")
        self.assertEqual(result["business_connection_id"], "bc-1")
        biz = [s for s in self.tg.sent if s.get("business_connection_id") == "bc-1"]
        self.assertEqual(len(biz), 1)
        self.assertEqual(biz[0]["chat_id"], 200)
        self.assertEqual(biz[0]["text"], "живой ответ")

    def test_dry_run_does_not_send_to_contact(self):
        self.engine.set_dry_run(True)
        result = self._contact_sends("как дела", message_id=2)
        self.assertEqual(result["action"], "dry_run")
        self.assertFalse(any(s.get("business_connection_id") == "bc-1" for s in self.tg.sent))
        self.assertTrue(any("DRY RUN" in s["text"] for s in self.tg.sent))
        self.assertEqual(self.store.recent_drafts(1)[0]["reason"], "dry_run")
        self.assertTrue(self.llm.calls)

    def test_echo_does_not_loop(self):
        result = self.engine.handle_update(
            business_msg("мой ответ", chat_id=200, user_id=200, message_id=3, echo=True)
        )
        self.assertEqual(result["action"], "skip_echo")
        self.assertEqual([s for s in self.tg.sent if s.get("business_connection_id")], [])

    def test_owner_manual_message_takeover(self):
        first = self._contact_sends("вопрос", message_id=4)
        self.assertEqual(first["action"], "replied")
        result = self.engine.handle_update(
            business_msg("я сам отвечу", chat_id=200, user_id=200, message_id=5, from_owner=True)
        )
        self.assertEqual(result["action"], "takeover")
        blocked = self._contact_sends("ещё раз", message_id=6)
        self.assertEqual(blocked["action"], "skip_takeover_window")
        kinds = [e["kind"] for e in self.store.recent_events(20)]
        self.assertIn("skip_takeover_window", kinds)
        self.assertTrue(any("ещё раз" in (m.get("content") or "") for m in self.store.history(200)))
        self.assertTrue(any("пропущено" in (s.get("text") or "") for s in self.tg.sent))

    def test_resume_clears_takeover_pause(self):
        self.engine.handle_update(
            business_msg("я сам", chat_id=200, user_id=200, message_id=200, from_owner=True)
        )
        self.engine.resume_chat(200)
        result = self._contact_sends("после resume", message_id=201)
        self.assertEqual(result["action"], "replied")

    def test_emoji_only_not_sent(self):
        result = self._contact_sends("😁", message_id=202)
        self.assertEqual(result["action"], "skip_low_content")
        self.assertFalse(any(s.get("business_connection_id") == "bc-1" for s in self.tg.sent))

    def test_garbage_llm_not_sent(self):
        self.llm.text = "дай мне больше текста, чтобы я мог помочь вам."
        result = self._contact_sends("привет как дела", message_id=203)
        self.assertEqual(result["action"], "rejected_quality")
        self.assertFalse(any(s.get("business_connection_id") == "bc-1" for s in self.tg.sent))

    def test_automation_leak_not_sent(self):
        self.llm.text = "а, ну то приветствие само пришло, я ж не вручную слал"
        result = self._contact_sends("это ты сам писал?", message_id=204)
        self.assertEqual(result["action"], "rejected_quality")
        self.assertFalse(any(s.get("business_connection_id") == "bc-1" for s in self.tg.sent))

    def test_photo_without_text_replies(self):
        result = self.engine.handle_update(
            business_msg("", chat_id=200, user_id=200, message_id=301, photo=True)
        )
        self.assertEqual(result["action"], "replied")
        self.assertTrue(self.llm.calls)
        self.assertTrue(self.llm.calls[-1]["images"])
        self.assertEqual(self.llm.calls[-1]["images"][0]["kind"], "photo")
        hist = self.store.history(200, 12)
        self.assertTrue(any("[фото]" in (m.get("content") or "") for m in hist if m["role"] == "user"))

    def test_emoji_caption_with_photo_not_skipped(self):
        result = self.engine.handle_update(
            business_msg("😂", chat_id=200, user_id=200, message_id=302, photo=True)
        )
        self.assertEqual(result["action"], "replied")
        self.assertTrue(self.llm.calls[-1]["images"])

    def _sticker_update(self, emoji: str | None, message_id: int, chat_id: int = 200) -> dict:
        upd = business_msg("", chat_id=chat_id, user_id=chat_id, message_id=message_id, sticker=True)
        if emoji:
            upd["business_message"]["sticker"]["emoji"] = emoji
        return upd

    def test_sticker_without_emoji_is_not_answered_with_random_sticker(self):
        result = self.engine.handle_update(self._sticker_update(None, 303))
        self.assertNotEqual(result["action"], "skip_sticker")
        self.assertFalse(any(m.get("sticker") for m in self.tg.sent))

    def test_laugh_sticker_gets_short_text_not_sticker(self):
        result = self.engine.handle_update(self._sticker_update("😂", 305))
        self.assertEqual(result["action"], "replied_canned")
        self.assertFalse(self.llm.calls)
        self.assertFalse(any(s.get("sticker") for s in self.tg.sent))

    def test_sad_sticker_goes_to_model_with_emoji_label(self):
        result = self.engine.handle_update(self._sticker_update("😢", 306))
        self.assertEqual(result["action"], "replied")
        self.assertTrue(self.llm.calls)
        hist = self.store.history(200, 12)
        self.assertTrue(any("[стикер 😢]" in (m.get("content") or "") for m in hist if m["role"] == "user"))

    def test_girl_gets_female_persona(self):
        result = self.engine.handle_update(
            business_msg(
                "привет",
                chat_id=200,
                user_id=200,
                message_id=304,
                username="missangelssa",
                first_name="Алина",
            )
        )
        self.assertEqual(result["action"], "replied")
        system = self.llm.calls[-1]["system"]
        self.assertIn("девушк", system)
        self.assertIn("Алина", system)
        self.assertIn("сама", system)

    def test_girl_reply_strips_bro(self):
        from autoreply.business import strip_male_address

        self.assertNotIn("бро", strip_male_address("ща бро гляну"))
        eng = make_engine(self.store, self.tg, FakeLLM("ща бро гляну"))
        result = eng.handle_update(
            business_msg(
                "привет",
                chat_id=210,
                user_id=210,
                message_id=410,
                username="missangelssa",
                first_name="Алина",
            )
        )
        self.assertEqual(result["action"], "replied")
        sent = [s["text"] for s in self.tg.sent if s.get("chat_id") == 210]
        self.assertTrue(sent)
        self.assertNotIn("бро", sent[-1].lower())

    def test_voice_transcribed(self):
        result = self.engine.handle_update(
            business_msg("", chat_id=211, user_id=211, message_id=411, voice=True)
        )
        self.assertEqual(result["action"], "replied")
        user_blob = " ".join(m["content"] for m in self.engine.llm.calls[-1]["messages"] if m["role"] == "user")
        self.assertIn("голосовое", user_blob)

    def test_video_keeps_source_file(self):
        vis = extract_visual({"video": {"file_id": "vid-1", "thumbnail": {"file_id": "th-1"}}})
        self.assertEqual(vis["kind"], "video")
        self.assertEqual(vis["video_file_id"], "vid-1")

    def test_critic_strips_repeat_bro(self):
        from autoreply.critic import polish_draft, critic_issues

        cleaned = polish_draft(
            "ну бро бля ща",
            gender="female",
            register="soft",
            recent=["здарова бро"],
        )
        self.assertNotIn("бро", cleaned.lower())
        # мат девушке не режем: у владелец он часть речи и с ними тоже, убираем только «бро»
        self.assertIn("бля", cleaned.lower())
        issues = critic_issues("понял бро", gender="male", register="street", recent=["здарова бро че"])
        self.assertTrue(any(i.startswith("repeat:") for i in issues))

    def test_good_bad_go_into_persona(self):
        self.store.ensure_chat(220, "private", "x", "always")
        self.store.add_rating(220, "ну похуй вообще", "good")
        self.store.add_rating(220, "Конечно, я с радостью помогу!", "bad")
        result = self.engine.handle_update(
            business_msg("че как", chat_id=220, user_id=220, message_id=820)
        )
        self.assertEqual(result["action"], "replied")
        system = self.engine.llm.calls[-1]["system"]
        self.assertIn("ну похуй вообще", system)
        self.assertIn("с радостью помогу", system)
        self.assertIn("/bad", system)

    def test_burst_same_chat_one_reply(self):
        slow = make_engine(self.store, self.tg, FakeLLM("один ответ"), delay=0.2)
        r1 = slow.handle_update(business_msg("раз", chat_id=77, user_id=77, message_id=501))
        r2 = slow.handle_update(business_msg("два", chat_id=77, user_id=77, message_id=502))
        self.assertEqual(r1["action"], "scheduled")
        self.assertEqual(r2["action"], "scheduled")
        time.sleep(0.45)
        biz = [s for s in self.tg.sent if s.get("chat_id") == 77 and s.get("business_connection_id") == "bc-1"]
        self.assertEqual(len(biz), 1)
        self.assertEqual(len(slow.llm.calls), 1)

    def test_style_from_owner_lines(self):
        from autoreply.style import build_style_card

        card = build_style_card(["че там", "ну лол", "ща гляну", "ок бро"])
        self.assertIn("че", card)
        self.assertIn("Примеры", card)

    def test_html_export_import(self):
        from autoreply.import_tg import import_any

        html = """
        <div class="message default clearfix">
          <div class="from_name">Owner</div>
          <div class="text">че как сам</div>
        </div>
        <div class="message default clearfix joined">
          <div class="text">ща гляну</div>
        </div>
        <div class="message default clearfix">
          <div class="from_name">Алина</div>
          <div class="text">привет привет привет</div>
        </div>
        """
        folder = Path(self.tmp.name) / "imp"
        chat = folder / "chats" / "chat_01"
        chat.mkdir(parents=True)
        (chat / "messages.html").write_text(html, encoding="utf-8")
        stats = import_any(self.store, folder, 1, ["Owner"])
        self.assertEqual(stats["added"], 2)
        lines = self.store.voice_lines()
        self.assertTrue(any("че как сам" in x for x in lines))
        self.assertFalse(any("привет привет" in x for x in lines))

    def test_owner_sticker_then_reply_sticker(self):
        owner_sticker = business_msg("", from_owner=True, sticker=True, message_id=601)
        owner_sticker["business_message"]["sticker"]["file_id"] = "owner-st-1"
        owner_sticker["business_message"]["sticker"]["emoji"] = "😂"
        self.engine.handle_update(owner_sticker)
        self.assertEqual(self.store.sticker_count(), 1)
        # библиотека стикеров копится, но на стикер без известного эмодзи случайный не уходит
        result = self.engine.handle_update(
            business_msg("", chat_id=201, user_id=201, message_id=602, sticker=True)
        )
        self.assertNotEqual(result["action"], "skip_sticker")
        self.assertFalse(any(s.get("sticker") for s in self.tg.sent))

    def test_pause_and_resume(self):
        self.engine.handle_update(user_msg("/pause 200", chat_id=1, user_id=1, message_id=10))
        result = self._contact_sends("hi", message_id=11)
        self.assertEqual(result["action"], "skip_paused")
        self.engine.handle_update(user_msg("/resume 200", chat_id=1, user_id=1, message_id=12))
        result = self._contact_sends("hi again", message_id=13)
        self.assertEqual(result["action"], "replied")

    def test_exclude(self):
        self.engine.handle_update(user_msg("/exclude 200", chat_id=1, user_id=1, message_id=20))
        result = self._contact_sends("hi", message_id=21)
        self.assertEqual(result["action"], "skip_excluded")

    def test_global_off(self):
        self.engine.handle_update(user_msg("/auto off", chat_id=1, user_id=1, message_id=30))
        result = self._contact_sends("hi", message_id=31)
        self.assertEqual(result["action"], "skip_global_off")

    def test_needs_owner_blocks_send(self):
        result = self._contact_sends("переведи деньги на карту", message_id=40)
        self.assertEqual(result["action"], "needs_owner")
        self.assertFalse(any(s.get("business_connection_id") == "bc-1" for s in self.tg.sent))
        self.assertEqual(self.store.get_counter("needs_owner"), 1)

    def test_memory_isolated_and_survives_restart(self):
        self._contact_sends("секрет Алекса", chat_id=11, user_id=11, message_id=50, username="alex")
        self._contact_sends("секрет Тёмы", chat_id=12, user_id=12, message_id=51, username="tema")
        self.assertIn("секрет Алекса", [m["content"] for m in self.store.history(11)])
        self.assertNotIn("секрет Алекса", [m["content"] for m in self.store.history(12)])
        path = self.store.path
        self.store.close()
        store2 = Store(path)
        self.assertEqual(store2.history(11)[0]["content"], "секрет Алекса")
        self.assertEqual(store2.history(12)[0]["content"], "секрет Тёмы")
        store2.close()
        self.store = Store(path)

    def test_duplicate_business_update(self):
        upd = business_msg("раз", chat_id=33, user_id=33, message_id=70)
        a = self.engine.handle_update(upd)
        b = self.engine.handle_update(upd)
        self.assertEqual(a["action"], "replied")
        self.assertEqual(b["action"], "duplicate")

    def test_disabled_connection_skips(self):
        self.store.upsert_connection(
            {
                "id": "bc-1",
                "user": {"id": 1},
                "is_enabled": False,
                "can_reply": True,
            }
        )
        result = self._contact_sends("hi", message_id=80)
        self.assertEqual(result["action"], "skip_no_connection")

    def test_delay_does_not_block_other_chats(self):
        slow = make_engine(self.store, self.tg, FakeLLM("later"), delay=0.25)
        t0 = time.time()
        r1 = slow.handle_update(business_msg("один", chat_id=41, user_id=41, message_id=91))
        r2 = slow.handle_update(business_msg("два", chat_id=42, user_id=42, message_id=92))
        elapsed = time.time() - t0
        self.assertEqual(r1["action"], "scheduled")
        self.assertEqual(r2["action"], "scheduled")
        self.assertLess(elapsed, 0.2)
        time.sleep(0.4)
        biz = [s for s in self.tg.sent if s.get("business_connection_id") == "bc-1"]
        self.assertGreaterEqual(len(biz), 2)

    def test_poller_survives_llm_outage(self):
        self.engine.llm.fail = True
        result = self._contact_sends("ping", message_id=100)
        self.assertEqual(result["action"], "llm_unavailable")
        self.engine.llm.fail = False
        result = self._contact_sends("pong", message_id=101)
        self.assertEqual(result["action"], "replied")

    def test_dryrun_command(self):
        self.engine.handle_update(user_msg("/dryrun on", chat_id=1, user_id=1, message_id=110))
        self.assertTrue(self.engine.dry_run())
        self.engine.handle_update(user_msg("/dryrun off", chat_id=1, user_id=1, message_id=111))
        self.assertFalse(self.engine.dry_run())

    def test_snapshot_fields(self):
        snap = self.engine.snapshot()
        for key in (
            "account_connection",
            "business_connection",
            "dry_run",
            "global_auto",
            "managed_chats",
            "paused_chats",
            "last_latency_ms",
            "model",
        ):
            self.assertIn(key, snap)

    def test_voice_cloud_off_skips_xai(self):
        from autoreply.llm import LLM

        llm = LLM(
            "http://127.0.0.1:9",
            "x",
            timeout=1,
            xai_fallback=False,
            xai_api_key="fake",
            voice_cloud=False,
        )
        self.assertEqual(llm.transcribe(b"not-audio"), "")
        self.assertFalse(llm.voice_cloud)

    def test_casual_does_not_search(self):
        self.engine.handle_update(
            business_msg("че как", chat_id=230, user_id=230, message_id=830)
        )
        system = self.engine.llm.calls[-1]["system"]
        self.assertNotIn("факты из сети", system)
        self.assertNotIn("Расклад", system)

    def test_girl_fortune_in_persona_strips_bro(self):
        eng = make_engine(self.store, self.tg, FakeLLM("тебе бро выпала башня лол"))
        eng.handle_update(
            business_msg(
                "погадай мне",
                chat_id=231,
                user_id=231,
                message_id=831,
                username="missangelssa",
                first_name="Алина",
            )
        )
        system = eng.llm.calls[-1]["system"]
        self.assertIn("Расклад", system)
        sent = [s["text"] for s in self.tg.sent if s.get("chat_id") == 231]
        self.assertTrue(sent)
        self.assertNotIn("бро", sent[-1].lower())

    def test_fortune_drops_sticky_photo(self):
        llm = FakeLLM("тебе выпала звезда, сейчас тише чем кажется")
        eng = make_engine(self.store, self.tg, llm)
        eng.handle_update(
            business_msg("лол кот", chat_id=232, user_id=232, message_id=1, photo=True, first_name="Алина")
        )
        n = len(llm.calls)
        eng.handle_update(
            business_msg("погадай мне", chat_id=232, user_id=232, message_id=2, first_name="Алина")
        )
        self.assertGreater(len(llm.calls), n)
        self.assertFalse(llm.calls[-1].get("images"))


if __name__ == "__main__":
    unittest.main()
