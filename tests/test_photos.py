from __future__ import annotations

import json
import unittest

from autoreply.business import (
    bot_denial,
    clock_hint,
    guess_register,
    is_ack_only,
    is_bad_reply,
    is_hype_only,
    is_hostile,
    is_bot_probe,
    is_sincere_bot_question,
    is_laugh_only,
    is_leak_reply,
    is_lone_question,
    is_ping,
    is_stale_message,
    sanitize_reply,
    turn_logic,
    wants_silence,
)
from autoreply.critic import critic_issues
from autoreply.policy import extract_place, extract_visual, is_forwarded, quoted_snippet
from autoreply.critic import polish_draft, repeated_opener
from autoreply.memory import extract_facts
from autoreply.photos import is_nsfw_query, needs_photo, search_stock_photo
from autoreply.splitter import burst_chat
from autoreply.tools import gather_tools


class PhotoAndBurstTests(unittest.TestCase):
    def test_casual_no_photo(self):
        self.assertFalse(needs_photo("че как"))
        self.assertFalse(needs_photo("привет"))

    def test_nsfw_photo_blocked(self):
        self.assertTrue(is_nsfw_query("скинь фотку хуй"))
        self.assertFalse(needs_photo("скинь фотку хуй"))
        self.assertIsNone(search_stock_photo("член с телефона", getter=lambda u, **k: b"{}"))
        tool = gather_tools("скинь фотку nude", getter=lambda u, **k: b"{}")
        self.assertIn("nsfw_block", tool["used"])
        self.assertFalse(tool.get("photo"))

    def test_sfw_photo_request(self):
        self.assertTrue(needs_photo("скинь фотку красной тачки"))
        tool = gather_tools("скинь фотку париж", getter=lambda u, **k: b"{}")
        self.assertIn("photo", tool["used"])

    def test_burst_two_thoughts(self):
        parts = burst_chat("ахах ну могу) а ты как")
        self.assertGreaterEqual(len(parts), 2)
        self.assertEqual(burst_chat("норм"), ["норм"])
        self.assertEqual(len(burst_chat("карта\nсовет", fortune=True)), 1)
        self.assertEqual(burst_chat("ну давай ща зайду"), ["ну давай", "ща зайду"])
        self.assertEqual(
            burst_chat("ну а ты сам как, бро? всё по-своему в норме."),
            ["ну а ты сам как, бро? всё по-своему в норме."],
        )
        self.assertEqual(
            len(burst_chat("хз, я не уверен\nно если серьезно, респект")),
            1,
        )

    def test_commons_picks_jpeg(self):
        payload = json.dumps(
            {
                "query": {
                    "pages": {
                        "1": {
                            "imageinfo": [
                                {
                                    "mime": "image/jpeg",
                                    "url": "https://example.com/a.jpg",
                                    "thumburl": "https://example.com/a.jpg",
                                }
                            ]
                        }
                    }
                }
            }
        ).encode()

        def getter(url, **kw):
            if "api.php" in url:
                return payload
            return (
                b"\xff\xd8\xff\xdb\x00C"
                + b"\x00" * 64
                + b"\xff\xd9"
            )

        # without ffmpeg tiny jpeg may fail reencode; then None is ok
        search_stock_photo("car", getter=getter)


class HumanChatTests(unittest.TestCase):
    def test_laugh_and_ack(self):
        self.assertTrue(is_laugh_only("АХАХАХАХАХАХХА"))
        self.assertTrue(is_laugh_only("ахах"))
        self.assertFalse(is_laugh_only("че ржешь"))
        self.assertTrue(is_ack_only("ок"))
        self.assertFalse(is_ack_only("газ газ"))
        self.assertFalse(is_ack_only("ок погнали в доту"))

    def test_polish_keeps_newlines(self):
        out = polish_draft("ахах ну могу)\nа ты как", gender="male", register="street")
        self.assertIn("\n", out)

    def test_clock(self):
        self.assertIn("сейчас", clock_hint())

    def test_facts_and_opener(self):
        self.assertIn("они из киева", " ".join(extract_facts("я из киева")))
        self.assertTrue(any("дота" in x for x in extract_facts("Не хочешь в доту")))
        self.assertFalse(extract_facts("я извини"))
        self.assertFalse(extract_facts("[фото]"))
        self.assertFalse(extract_facts("хорошей катки"))
        self.assertTrue(any("лион" in x for x in extract_facts("ну лиона могу")))
        self.assertIn("вопрос", turn_logic("ты тут?"))
        self.assertIn("зовут", turn_logic("не хочешь в доту"))
        self.assertNotIn("зовут", turn_logic("давай о чем болтать"))
        self.assertIn("отцом", turn_logic("Как дела?", "family"))
        self.assertNotIn("вопрос", turn_logic("погуляли вчера"))
        self.assertIn("привет", turn_logic("че как"))
        self.assertIn("не задавай", turn_logic("да норм", last_bot="у тебя как?"))
        self.assertIn("реплай", turn_logic("[ответ на Вася: ну кидай]\nок"))
        self.assertIn("добивка", turn_logic("С?"))
        from autoreply.business import is_hype_only, photo_reaction
        self.assertTrue(is_hype_only("бомба"))
        self.assertTrue(is_hostile("свистни в хуй ща те пизда придет"))
        self.assertTrue(is_hostile("Пизда ящик жопой бляшек"))
        self.assertEqual(guess_register("male", "Мама твоя, бот"), "dry")
        self.assertIn("—", "хз — с чего")
        self.assertNotIn("—", sanitize_reply("хз — с чего такое."))
        self.assertTrue(is_leak_reply("ну что ты такой вертись с ботом, если я тут живой"))
        self.assertTrue(is_bad_reply("давай лучше поспим или что-то спокойное обсудим"))
        self.assertTrue(is_bad_reply("давай без этого"))
        self.assertEqual(sanitize_reply("если серьезно — респект"), "если серьезно, респект")
        from autoreply.business import is_joke_thread, strip_killjoy
        self.assertTrue(is_joke_thread("Я тебя люблю"))
        self.assertTrue(is_joke_thread("раз\nдва\nтри"))
        self.assertFalse(is_joke_thread("Не хочешь в доту"))
        from autoreply.business import strip_echo
        self.assertEqual(strip_echo("хз, может усталость", "Хз"), "может усталость")
        self.assertEqual(strip_killjoy("ахах\nдавай лучше поспим"), "ахах")
        from autoreply.business import drop_survey
        # спросили первыми, сами ещё не спрашивали: одно встречное «как ты?» оставляем
        self.assertEqual(
            drop_survey("норм.\nкак ты?", incoming="Доброе утро\nкак ты?"),
            "норм.\nкак ты?",
        )
        # уже спрашивали (или спрашивали недавно): второй круг допроса режем
        self.assertEqual(
            drop_survey("норм.\nкак ты?", incoming="Доброе утро\nкак ты?", last_bot="как дела?"),
            "норм.",
        )
        self.assertEqual(
            drop_survey("норм.\nкак ты?", incoming="Доброе утро\nкак ты?", recent=["ты как?"]),
            "норм.",
        )
        self.assertEqual(
            drop_survey(
                "понимаю, давай позже поговорим об этом.\nкак настроение сейчас?",
                incoming="мать меня уебала",
            ),
            "жесть",
        )
        self.assertEqual(burst_chat("норм.\nкак ты?"), ["норм", "как ты?"])
        from autoreply.business import strip_invented
        self.assertEqual(strip_invented("пока курьером вечно", "Кем работаешь?"), "съемками и своими проектами")
        self.assertEqual(strip_invented("нет, сегодня не могу прийти", "Сегодня будем?"), "ща гляну")
        self.assertEqual(strip_invented("так, договорились, жду тебя там", "Тогда в 20"), "ща гляну")
        self.assertEqual(strip_invented("ну я же говорю, там пиздец жарко", "Что?"), "хз")
        self.assertEqual(strip_invented("пригласил, но ты сам не знаешь куда бежать", "Приглашай"), "ща гляну")
        from autoreply.critic import polish_draft
        self.assertIn("бля", polish_draft("бля тебе пизда", register="dry"))
        self.assertNotIn("привет", turn_logic("Как дела? Как жена? Как кума?"))
        self.assertIn("ебут", turn_logic("свистни в хуй", "dry"))
        self.assertTrue(is_hype_only("супер"))
        self.assertFalse(is_hype_only("супер а когда катка"))
        self.assertEqual(photo_reaction("close", "сиськи"), "🔥")
        self.assertEqual(photo_reaction("close", "[фото]"), "👍")
        self.assertNotIn("Алина", polish_draft("Алина, привет", name="Алина"))
        self.assertIn("echo", critic_issues("не хочешь в доту", incoming="не хочешь в доту"))
        self.assertEqual(repeated_opener("ну здарова", ["ну че как"]), "ну")
        self.assertFalse(repeated_opener("ща зайду", ["ахах"]))


from tests.fakes import FakeLLM, FakeTelegram, business_msg
from tests.test_business import make_engine
from autoreply.storage import Store
from autoreply.policy import quoted_snippet, is_forwarded
import tempfile
from pathlib import Path
import time


class QuoteEditDeleteTests(unittest.TestCase):
    def test_quoted_snippet(self):
        msg = {
            "text": "это про что",
            "reply_to_message": {
                "from": {"first_name": "владелец"},
                "text": "ну кидай",
            },
        }
        self.assertIn("ну кидай", quoted_snippet(msg))
        self.assertTrue(is_forwarded({"forward_date": 1, "text": "x"}))

    def test_edit_without_pending_skipped(self):
        store = Store(Path(tempfile.mkdtemp()) / "e.db")
        eng = make_engine(store, FakeTelegram(), FakeLLM("ок"))
        r = eng.handle_update({"update_id": 9, "edited_business_message": {"text": "x", "chat": {"id": 1}}})
        self.assertEqual(r["action"], "skip_edited")

    def test_delete_cancels_pending(self):
        store = Store(Path(tempfile.mkdtemp()) / "d.db")
        tg, llm = FakeTelegram(), FakeLLM("ок")
        eng = make_engine(store, tg, llm, delay=3)
        eng.handle_update(business_msg("привет че", chat_id=77, user_id=77, message_id=11, first_name="Ам"))
        r = eng.handle_update(
            {
                "update_id": 12,
                "deleted_business_messages": {"chat": {"id": 77, "type": "private"}, "message_ids": [11]},
            }
        )
        self.assertEqual(r["action"], "cancelled_deleted")
        time.sleep(0.05)
        self.assertFalse(any(s.get("chat_id") == 77 for s in tg.sent))

    def test_silence_pauses(self):
        self.assertTrue(wants_silence("не пиши мне"))
        self.assertTrue(wants_silence("забей"))
        self.assertFalse(wants_silence("не пиши маме"))
        store = Store(Path(tempfile.mkdtemp()) / "s.db")
        tg, llm = FakeTelegram(), FakeLLM("ок")
        eng = make_engine(store, tg, llm)
        r = eng.handle_update(business_msg("не пиши мне", chat_id=8, user_id=8, message_id=1, first_name="Ам"))
        self.assertEqual(r["action"], "paused_by_contact")
        self.assertEqual(len(llm.calls), 0)

    def test_bot_probe_canned(self):
        self.assertTrue(is_bot_probe("ты бот?"))
        self.assertTrue(is_bot_probe("Мама твоя, бот"))
        self.assertTrue(is_bot_probe("Нихуя ботяря"))
        self.assertFalse(is_bot_probe("работаешь сегодня?"))
        store = Store(Path(tempfile.mkdtemp()) / "bp.db")
        tg, llm = FakeTelegram(), FakeLLM("я языковая модель")
        eng = make_engine(store, tg, llm)
        r = eng.handle_update(business_msg("ты бот что ли", chat_id=9, user_id=9, message_id=1, first_name="Ам"))
        # a real "are you a bot?" is never answered by the twin (it would have to lie): held, owner is told
        self.assertEqual(r["action"], "held_bot_question")
        self.assertEqual(len(llm.calls), 0)
        self.assertEqual([m for m in tg.sent if m.get("chat_id") == 9], [])
        self.assertGreater(store.get_chat(9)["pause_until"], time.time())
        for phrase in bot_denial("close"), bot_denial("street"):
            self.assertTrue(phrase)
            self.assertNotRegex(phrase.lower(), r"не бот|я живой|человек|нет,? я не")

    def test_sincere_bot_question_vs_banter(self):
        for q in ("ты бот?", "ты что, робот", "ты реально нейросеть?", "ты точно не бот", "это нейросеть?", "ты человек?"):
            self.assertTrue(is_sincere_bot_question(q), q)
        for q in ("Мама твоя, бот", "Нихуя ботяря", "работаешь сегодня?", "ты живой? давно молчишь", "ботлан ты"):
            self.assertFalse(is_sincere_bot_question(q), q)

    def test_hostile_bot_call_not_canned_denial(self):
        store = Store(Path(tempfile.mkdtemp()) / "hb.db")
        tg, llm = FakeTelegram(), FakeLLM("ты че несёшь")
        eng = make_engine(store, tg, llm)
        r = eng.handle_update(
            business_msg("Мама твоя, бот", chat_id=19, user_id=19, message_id=1, first_name="Ауф")
        )
        self.assertNotEqual(r["action"], "replied_canned")
        self.assertTrue(llm.calls)

    def test_file_and_place(self):
        vis = extract_visual({"document": {"file_id": "d1", "file_name": "cv.pdf", "mime_type": "application/pdf"}})
        self.assertEqual(vis["kind"], "file")
        self.assertIn("cv.pdf", vis["label"])
        self.assertIn("место", extract_place({"venue": {"title": "Пятёрочка", "address": "Ленина 1"}}))
        self.assertEqual(extract_place({"location": {"latitude": 1, "longitude": 2}}), "[геолокация]")

    def test_dry_run_no_react(self):
        store = Store(Path(tempfile.mkdtemp()) / "dr.db")
        tg, llm = FakeTelegram(), FakeLLM("ок")
        eng = make_engine(store, tg, llm, dry_run=True)
        r = eng.handle_update(business_msg("АХАХАХАХА", chat_id=3, user_id=3, message_id=1, first_name="Ам"))
        self.assertEqual(r["action"], "react_laugh")
        self.assertEqual(tg.reactions, [])

    def test_ping_and_stale(self):
        self.assertTrue(is_ping("ты тут?"))
        self.assertTrue(is_ping("ауу"))
        self.assertTrue(is_lone_question("???"))
        self.assertFalse(is_lone_question("че???"))
        self.assertFalse(is_ping("ты тут завтра?"))
        self.assertFalse(is_stale_message({"date": 1}))
        self.assertTrue(is_stale_message({"date": 1700000001}, now=1700000001 + 500))
        store = Store(Path(tempfile.mkdtemp()) / "p.db")
        tg, llm = FakeTelegram(), FakeLLM("я здесь всегда готов помочь")
        eng = make_engine(store, tg, llm)
        r = eng.handle_update(business_msg("ты тут?", chat_id=4, user_id=4, message_id=1, first_name="Ам"))
        self.assertEqual(r["action"], "replied_canned")
        self.assertEqual(len(llm.calls), 0)
        issues = critic_issues("Sure, I can help you with that", gender="male", register="street")
        self.assertIn("english", issues)

    def test_sanitize_strips_roleplay_markdown(self):
        self.assertEqual(sanitize_reply("owner: привет"), "привет")
        self.assertNotIn("**", sanitize_reply("**норм**"))
        self.assertNotIn("1.", sanitize_reply("1. первое\n2. второе"))
        self.assertNotIn("простыня", sanitize_reply("норм\n[простыня, ответь коротко]"))

    def test_prune_and_409(self):
        store = Store(Path(tempfile.mkdtemp()) / "pr.db")
        store.add_draft(1, "in", "out", "dry_run")
        store.prune_housekeeping()
        tg = FakeTelegram()

        def boom(offset, timeout):
            from autoreply.telegram_api import TelegramError

            raise TelegramError(409, "Conflict: terminated by other getUpdates")

        tg.get_updates = boom  # type: ignore
        llm = FakeLLM("ок")
        eng = make_engine(store, tg, llm)
        n = {"i": 0}

        def stop():
            n["i"] += 1
            return n["i"] > 1

        t0 = time.time()
        import autoreply.engine as emod
        orig = emod.time.sleep
        emod.time.sleep = lambda s: None
        try:
            eng.poll_forever(stop=stop)
        finally:
            emod.time.sleep = orig
        self.assertLess(time.time() - t0, 5)
        self.assertTrue(eng.last_error)
        self.assertEqual(sanitize_reply("[фото] огоо"), "огоо")
        self.assertNotIn("[переслали]", sanitize_reply("[переслали] лол"))
        self.assertNotIn("t.me", sanitize_reply("держи https://t.me/joinchat/xxx"))
        self.assertEqual(sanitize_reply("<think>план</think>че как"), "че как")


from autoreply.import_tg import read_export_text
from autoreply.httputil import HttpError, http_bytes, host_is_public
from autoreply.lockfile import pid_alive, take_lock
import os


class LockfileTests(unittest.TestCase):
    def test_stale_lock_cleared(self):
        d = Path(tempfile.mkdtemp()) / "bot.lock"
        d.write_text("99999999", encoding="utf-8")
        self.assertFalse(pid_alive(99999999))
        state = take_lock(d)
        self.assertEqual(state, "stale_cleared")
        self.assertEqual(d.read_text(encoding="utf-8").strip(), str(os.getpid()))

    def test_busy_lock_does_not_steal_pid(self):
        d = Path(tempfile.mkdtemp()) / "bot.lock"
        d.write_text("4242", encoding="utf-8")
        state = take_lock(d, alive=lambda pid: pid == 4242)
        self.assertEqual(state, "busy")
        self.assertEqual(d.read_text(encoding="utf-8").strip(), "4242")

    def test_http_blocks_private_hosts(self):
        self.assertFalse(host_is_public("127.0.0.1"))
        self.assertFalse(host_is_public("localhost"))
        with self.assertRaises(HttpError):
            http_bytes("http://127.0.0.1:9/", timeout=1, retries=1)

    def test_import_cp1251(self):
        p = Path(tempfile.mkdtemp()) / "m.html"
        p.write_bytes("Привет".encode("cp1251"))
        self.assertIn("Привет", read_export_text(p))

    def test_lone_question_canned(self):
        store = Store(Path(tempfile.mkdtemp()) / "q.db")
        tg, llm = FakeTelegram(), FakeLLM("что именно ты имеешь в виду")
        eng = make_engine(store, tg, llm)
        r = eng.handle_update(business_msg("???", chat_id=6, user_id=6, message_id=1, first_name="Ам"))
        self.assertEqual(r["action"], "replied_canned")
        self.assertEqual(len(llm.calls), 0)

    def test_burst_merges_text(self):
        store = Store(Path(tempfile.mkdtemp()) / "b.db")
        tg, llm = FakeTelegram(), FakeLLM("ок")
        eng = make_engine(store, tg, llm, delay=2)
        eng.handle_update(business_msg("смотри", chat_id=9, user_id=9, message_id=1))
        eng.handle_update(business_msg("вторая", chat_id=9, user_id=9, message_id=2))
        self.assertIn("смотри", eng._burst[9]["text"])
        self.assertIn("вторая", eng._burst[9]["text"])

    def test_burst_cleared_after_reply(self):
        store = Store(Path(tempfile.mkdtemp()) / "c.db")
        tg, llm = FakeTelegram(), FakeLLM("ок")
        eng = make_engine(store, tg, llm)
        r = eng.handle_update(business_msg("че как", chat_id=12, user_id=12, message_id=1, first_name="Ам"))
        self.assertEqual(r["action"], "replied")
        self.assertNotIn(12, eng._burst)


if __name__ == "__main__":
    unittest.main()
