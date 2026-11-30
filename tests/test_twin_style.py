"""Стиль автоответчика: пачки коротких сообщений, политика стикеров, круг примеров few-shot, сводка диалога, метрики.

Всё без сети и без Ollama: модель подменена FakeLLM, примеры — синтетические файлы.
"""
from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from autoreply.business import (
    PERSONA_LOCK,
    STICKER_LAUGH,
    STICKER_LOVE,
    STICKER_SAD,
    is_leak_reply,
    sanitize_reply,
    sticker_answer,
)
from autoreply.fewshot import FewShot
from autoreply.policy import extract_visual
from autoreply.splitter import BUBBLE_MAX_CHARS, MAX_BUBBLES, burst_chat
from autoreply.storage import Store
from autoreply.twin import style_metrics as sm
from tests.fakes import FakeLLM, FakeTelegram, business_msg
from tests.test_business import make_engine


# ---------------------------------------------------------------- метрики стиля
class BubblesAndProfileTests(unittest.TestCase):
    REAL = [["привет", "как ты?"], ["бля"], ["ахах", "пиздец", "ну ты даешь"]]

    def test_bubbles_from_list_string_and_slash(self):
        self.assertEqual(sm.bubbles(["а", " б "]), ["а", "б"])
        self.assertEqual(sm.bubbles("а\nб"), ["а", "б"])
        self.assertEqual(sm.bubbles("а / б / в"), ["а", "б", "в"])
        self.assertEqual(sm.bubbles("и/или"), ["и/или"])
        self.assertEqual(sm.bubbles(""), [])
        self.assertEqual(sm.bubbles(["", "  "]), [])

    def test_norm_drops_punctuation_and_case(self):
        self.assertEqual(sm.norm("  Ну, ЖИЗА!!! "), "ну жиза")

    def test_filler_detection(self):
        self.assertTrue(sm.is_filler("Жесть конечно"))
        self.assertTrue(sm.is_filler("ну бывает."))
        self.assertTrue(sm.is_filler("Типа того"))
        self.assertFalse(sm.is_filler("жесть, у меня тоже такое было"))

    def test_profile_counts(self):
        p = sm.profile(self.REAL)
        self.assertEqual(p["replies"], 3)
        self.assertEqual(p["bubbles"], 6)
        self.assertEqual(p["bubbles_per_reply"], 2.0)
        self.assertAlmostEqual(p["multi_share"], 0.667, places=3)
        self.assertEqual(p["bubble_len_median"], 6.0)
        self.assertEqual(p["reply_len_median"], 13.0)
        self.assertAlmostEqual(p["question_share"], 0.167, places=3)
        self.assertAlmostEqual(p["mat_share"], 0.333, places=3)
        self.assertAlmostEqual(p["filler_share"], 0.167, places=3)
        self.assertEqual(p["lower_start_share"], 1.0)
        self.assertEqual(p["period_end_share"], 0.0)
        self.assertEqual(p["distinct_share"], 1.0)

    def test_profile_empty(self):
        self.assertEqual(sm.profile([]), {"replies": 0})
        self.assertEqual(sm.profile([[], ""]), {"replies": 0})

    def test_period_and_ellipsis(self):
        p = sm.profile([["ну всё."], ["ладно..."]])
        self.assertEqual(p["period_end_share"], 0.5)

    def test_top_reply_share_detects_parroting(self):
        p = sm.profile([["Жесть конечно"]] * 9 + [["ну привет"]])
        self.assertEqual(p["top_reply_share"], 0.9)
        self.assertEqual(p["distinct_share"], 0.2)

    def test_too_far_flags_one_filler_bubble_bot(self):
        real = sm.profile(self.REAL)
        bot = sm.profile([["Жесть конечно"]] * 10)
        far = sm.too_far(real, bot)
        self.assertIn("bubbles_per_reply", far)
        self.assertIn("multi_share", far)
        self.assertIn("filler_share", far)

    def test_too_far_empty_for_same_profile(self):
        real = sm.profile(self.REAL)
        self.assertEqual(sm.too_far(real, real), [])
        self.assertTrue(all(v == 0 for v in sm.gaps(real, real).values()))

    def test_report_lists_every_metric(self):
        text = sm.report(sm.profile(self.REAL), sm.profile([["окей"]]))
        for key in ("bubbles_per_reply", "multi_share", "filler_share", "далеко от владелец"):
            self.assertIn(key, text)

    def test_real_dataset_is_bubble_style(self):
        path = Path(__file__).resolve().parent.parent / "data" / "twin_dataset.jsonl"
        if not path.exists():
            self.skipTest("нет data/twin_dataset.jsonl")
        replies = []
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
            if i >= 3000:
                break
            replies.append(json.loads(line)["reply"])
        p = sm.profile(replies)
        # опора для всего остального: владелец пишет пачками коротких сообщений без точки в конце
        self.assertGreater(p["multi_share"], 0.45)
        self.assertLess(p["bubble_len_median"], 25)
        self.assertLess(p["period_end_share"], 0.06)
        self.assertGreater(p["bubbles_per_reply"], 1.8)


# ---------------------------------------------------------------- разбивка на пузыри
class BurstChatBubbleTests(unittest.TestCase):
    def test_three_short_lines_with_question_stay_three_bubbles(self):
        self.assertEqual(
            burst_chat("привет привет\nкак ты?\nкак самочувствие?"),
            ["привет привет", "как ты?", "как самочувствие?"],
        )

    def test_statement_then_question_is_two_bubbles(self):
        self.assertEqual(burst_chat("норм.\nкак ты?"), ["норм", "как ты?"])

    def test_four_bubbles_allowed_five_not(self):
        four = "а\nб\nв\nг"
        self.assertEqual(burst_chat(four), ["а", "б", "в", "г"])
        self.assertEqual(MAX_BUBBLES, 4)
        self.assertEqual(len(burst_chat("а\nб\nв\nг\nд")), 1)

    def test_long_line_is_not_a_bubble(self):
        long_line = "я " + "очень " * 12 + "устал"
        self.assertGreater(len(long_line), BUBBLE_MAX_CHARS)
        self.assertEqual(len(burst_chat(f"ну да\n{long_line}")), 1)

    def test_bubble_limit_boundary(self):
        ok = "а" * BUBBLE_MAX_CHARS
        self.assertEqual(burst_chat(f"{ok}\nну"), [ok, "ну"])
        self.assertEqual(len(burst_chat(f"{ok}я\nну")), 1)

    def test_trailing_period_is_dropped_ellipsis_kept(self):
        self.assertEqual(burst_chat("ну всё.\nладно..."), ["ну всё", "ладно..."])
        self.assertEqual(burst_chat("ну..\nлан"), ["ну..", "лан"])

    def test_single_line_untouched(self):
        self.assertEqual(burst_chat("норм"), ["норм"])
        self.assertEqual(burst_chat("  норм  "), ["норм"])

    def test_empty_and_blank(self):
        self.assertEqual(burst_chat(""), [])
        self.assertEqual(burst_chat("   \n  "), [])

    def test_fortune_stays_one_message(self):
        self.assertEqual(len(burst_chat("карта\nсовет", fortune=True)), 1)

    def test_aiish_phrases_do_not_become_bubbles(self):
        self.assertEqual(len(burst_chat("хз, я не уверен\nно если серьезно, респект")), 1)

    def test_blank_lines_between_bubbles_ignored(self):
        self.assertEqual(burst_chat("а\n\nб"), ["а", "б"])

    def test_many_long_question_lines_are_joined_as_before(self):
        raw = "\n".join(["вот такая длинная строка про всё на свете и ещё немного сверху?"] * 5)
        self.assertEqual(len(burst_chat(raw)), 1)

    def test_old_pairs_still_split(self):
        self.assertEqual(burst_chat("ну давай ща зайду"), ["ну давай", "ща зайду"])


# ---------------------------------------------------------------- разбор ответа модели
class SanitizeBubbleTests(unittest.TestCase):
    def test_slash_separator_becomes_newlines(self):
        self.assertEqual(sanitize_reply("привет / как ты?"), "привет\nкак ты?")
        self.assertEqual(sanitize_reply("бля / да / ну"), "бля\nда\nну")

    def test_slash_inside_words_and_numbers_untouched(self):
        self.assertEqual(sanitize_reply("и/или"), "и/или")
        self.assertEqual(sanitize_reply("работаем 24/7"), "работаем 24/7")

    def test_existing_newlines_win_over_slash(self):
        self.assertEqual(sanitize_reply("привет\nа / б"), "привет\nа / б")

    def test_cap_on_lines(self):
        out = sanitize_reply(" / ".join(str(i) for i in range(9)))
        self.assertEqual(len(out.splitlines()), 6)

    def test_sticker_label_with_emoji_never_leaks(self):
        self.assertEqual(sanitize_reply("[стикер 😢] ага"), "ага")
        self.assertEqual(sanitize_reply("[стикер] ага"), "ага")

    def test_role_prefix_and_markdown_stripped(self):
        self.assertEqual(sanitize_reply("**я:** норм"), "норм")
        self.assertEqual(sanitize_reply("я: норм\nони: ага"), "норм\nага")
        self.assertEqual(sanitize_reply("они же сказали"), "они же сказали")


# ---------------------------------------------------------------- стикеры
class StickerPolicyTests(unittest.TestCase):
    def test_no_emoji_goes_to_model_except_dry_family(self):
        for reg in ("close", "soft", "street"):
            self.assertEqual(sticker_answer(None, reg), ("llm", ""))
            self.assertEqual(sticker_answer("", reg), ("llm", ""))
        for reg in ("dry", "family"):
            self.assertEqual(sticker_answer(None, reg), ("skip", ""))
            self.assertEqual(sticker_answer("😳", reg), ("skip", ""))
        self.assertEqual(sticker_answer("😳", "street"), ("llm", ""))

    def test_laugh_gets_short_text(self):
        for e in STICKER_LAUGH:
            for reg in ("close", "soft", "street"):
                kind, txt = sticker_answer(e, reg)
                self.assertEqual(kind, "text")
                self.assertTrue(txt.startswith(("ах", "хах", "пхпх")), txt)

    def test_laugh_with_dad_or_dry_is_silence(self):
        self.assertEqual(sticker_answer("😂", "family"), ("skip", ""))
        self.assertEqual(sticker_answer("🤣", "dry"), ("skip", ""))

    def test_love_only_for_close_circle(self):
        kind, txt = sticker_answer("🥰", "close")
        self.assertEqual((kind, txt in ("🥰", "😘")), ("text", True))
        self.assertEqual(sticker_answer("😍", "soft")[0], "text")
        self.assertEqual(sticker_answer("🥰", "street"), ("skip", ""))
        self.assertEqual(sticker_answer("❤", "family"), ("skip", ""))

    def test_sad_goes_to_model(self):
        for e in STICKER_SAD:
            self.assertEqual(sticker_answer(e, "close"), ("llm", ""))

    def test_variation_selector_is_ignored(self):
        self.assertEqual(sticker_answer("❤️", "close")[0], "text")

    def test_wave_is_sticker_or_text(self):
        with mock.patch("autoreply.business.random.random", return_value=0.1):
            self.assertEqual(sticker_answer("👋", "street"), ("sticker", "👋"))
        with mock.patch("autoreply.business.random.random", return_value=0.9):
            self.assertEqual(sticker_answer("👋", "street"), ("text", "привет"))

    def test_unknown_emoji_goes_to_model(self):
        for e in ("🌟", "🥴", "👅", "🔥", "🎉"):
            self.assertEqual(sticker_answer(e, "close"), ("llm", ""))
            self.assertEqual(sticker_answer(e, "family"), ("skip", ""))

    def test_sets_do_not_overlap(self):
        self.assertFalse(STICKER_LAUGH & STICKER_LOVE)
        self.assertFalse(STICKER_LAUGH & STICKER_SAD)
        self.assertFalse(STICKER_LOVE & STICKER_SAD)


class StickerLabelTests(unittest.TestCase):
    def _msg(self, **sticker):
        base = {"file_id": "st-1", "is_animated": False, "is_video": False}
        base.update(sticker)
        return {"sticker": base}

    def test_label_has_emoji(self):
        self.assertEqual(extract_visual(self._msg(emoji="😍"))["label"], "[стикер 😍]")

    def test_label_without_emoji(self):
        self.assertEqual(extract_visual(self._msg())["label"], "[стикер]")

    def test_animated_sticker_uses_thumbnail_and_keeps_emoji(self):
        v = extract_visual(self._msg(emoji="😂", is_animated=True, thumbnail={"file_id": "th-1"}))
        self.assertEqual((v["file_id"], v["label"]), ("th-1", "[стикер 😂]"))

    def test_animated_without_thumbnail_is_no_visual(self):
        self.assertIsNone(extract_visual(self._msg(emoji="😂", is_animated=True)))


class EngineBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "t.db")
        self.tg = FakeTelegram()
        self.llm = FakeLLM("живой ответ")
        self.engine = make_engine(self.store, self.tg, self.llm)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def chat(self, chat_id=200, tone=None, gender=None):
        self.store.ensure_chat(chat_id, "private", "Alex", "always")
        if tone or gender:
            self.store.set_chat_profile(chat_id, tone=tone, gender=gender)

    def sticker(self, emoji, message_id, chat_id=200):
        upd = business_msg("", chat_id=chat_id, user_id=chat_id, message_id=message_id, sticker=True)
        if emoji:
            upd["business_message"]["sticker"]["emoji"] = emoji
        return self.engine.handle_update(upd)

    def texts(self):
        return [s["text"] for s in self.tg.sent if "text" in s]


class StickerEngineTests(EngineBase):
    def test_laugh_sticker_close_friend_gets_text_only(self):
        self.chat(tone="close")
        r = self.sticker("😂", 10)
        self.assertEqual(r["action"], "replied_canned")
        self.assertFalse(self.llm.calls)
        self.assertEqual(len(self.texts()), 1)
        self.assertFalse([s for s in self.tg.sent if "sticker" in s])

    def test_love_sticker_close_gets_emoji_text(self):
        self.chat(tone="close")
        r = self.sticker("🥰", 11)
        self.assertEqual(r["action"], "replied_canned")
        self.assertIn(self.texts()[0], ("🥰", "😘"))

    def test_love_sticker_dry_contact_is_silence(self):
        self.chat(tone="dry")
        r = self.sticker("🥰", 12)
        self.assertEqual(r["action"], "skip_sticker")
        self.assertFalse([m for m in self.tg.sent if m.get("business_connection_id")])

    def test_unknown_sticker_never_gets_random_sticker_even_with_library(self):
        for i in range(5):
            self.store.add_sticker(f"lib-{i}", f"u-{i}", "🙂")
        self.chat(tone="close")
        r = self.sticker(None, 13)
        self.assertNotEqual(r["action"], "skip_sticker")
        self.assertFalse([s for s in self.tg.sent if "sticker" in s])

    def test_sad_sticker_asks_model_and_history_has_emoji(self):
        self.chat(tone="close")
        r = self.sticker("😢", 14)
        self.assertEqual(r["action"], "replied")
        self.assertTrue(self.llm.calls)
        hist = [m["content"] for m in self.store.history(200, 12) if m["role"] == "user"]
        self.assertIn("[стикер 😢]", hist)

    def test_second_sticker_right_after_reply_is_not_answered(self):
        self.chat(tone="close")
        self.assertEqual(self.sticker("😂", 15)["action"], "replied_canned")
        self.assertEqual(self.sticker("😂", 16)["action"], "skip_sticker_flood")
        self.assertEqual(len(self.texts()), 1)

    def test_dad_laugh_sticker_silence(self):
        self.chat(tone="family")
        self.assertEqual(self.sticker("😂", 17)["action"], "skip_sticker")

    def test_no_reaction_calls_for_stickers(self):
        self.chat(tone="close")
        for i, e in enumerate(("😂", None, "🥰")):
            self.sticker(e, 20 + i, chat_id=300 + i)
        self.assertTrue(all(r["emoji"] == "👍" for r in self.tg.reactions))

    def test_dry_run_sticker_reply_is_draft_not_sent(self):
        self.engine.set_dry_run(True)
        self.chat(tone="close")
        r = self.sticker("😂", 30)
        self.assertEqual(r["action"], "dry_run")
        self.assertEqual(r["draft"] in ("ахах", "ахахах", "хах", "пхпх", "ахаха"), True)
        self.assertFalse([s for s in self.tg.sent if s.get("business_connection_id") == "bc-1"])
        self.assertEqual(self.store.recent_drafts(1)[0]["reason"], "dry_run")


# ---------------------------------------------------------------- few-shot: круг примеров
class FewShotCircleTests(unittest.TestCase):
    def _fs(self, rows):
        d = Path(tempfile.mkdtemp())
        (d / "twin_examples.jsonl").write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8"
        )
        return FewShot(d)

    def test_work_example_is_hidden_from_friend_chat(self):
        fs = self._fs([
            {"context": ["связь потерялась"], "reply": ["жду обратную связь по макету"], "contact_key": "клиент"},
            {"context": ["связь потерялась"], "reply": ["блютуз включи"], "contact_key": "подруга"},
        ])
        replies = [r for _c, r in fs.search("связь потерялась", k=4)]
        self.assertIn("блютуз включи", replies)
        self.assertNotIn("жду обратную связь по макету", replies)

    def test_work_example_available_when_query_is_about_work(self):
        fs = self._fs([
            {"context": ["как с макетом"], "reply": ["правки внёс, смотри макет"], "contact_key": "клиент"},
        ])
        self.assertTrue(fs.search("как с макетом", k=3))

    def test_formal_contact_examples_demoted(self):
        rows = [{"context": [f"вопрос номер {i}"], "reply": ["Здравствуйте, вам ответят"], "contact_key": "шеф"}
                for i in range(25)]
        rows += [{"context": ["как твои дела сегодня"], "reply": ["Здравствуйте, всё хорошо"], "contact_key": "шеф"},
                 {"context": ["как твои дела сегодня"], "reply": ["норм, сам как"], "contact_key": "друг"}]
        fs = self._fs(rows)
        fs._load()
        self.assertTrue(any(e.formal for e in fs._items if e.contact == "шеф"))
        hits = fs.search("как твои дела сегодня", k=1)
        self.assertEqual(hits[0][1], "норм, сам как")

    def test_gender_inferred_from_own_verbs(self):
        rows = [{"context": [f"я устала {i}"], "reply": [f"бывает {i}"], "contact_key": "анна"} for i in range(3)]
        rows += [{"context": [f"я устал {i}"], "reply": [f"бывает {i}!"], "contact_key": "борис"} for i in range(3)]
        fs = self._fs(rows)
        fs._load()
        self.assertEqual({e.cgender for e in fs._items if e.contact == "анна"}, {"female"})
        self.assertEqual({e.cgender for e in fs._items if e.contact == "борис"}, {"male"})

    def test_gender_bonus_prefers_same_gender_circle(self):
        fs = self._fs([
            {"context": ["как насчёт гулять"], "reply": ["го сходим"], "contact_key": "анна"},
            {"context": ["как насчёт гулять"], "reply": ["давай вечером"], "contact_key": "борис"},
        ])
        fs._load()
        for e in fs._items:
            e.cgender = "female" if e.contact == "анна" else "male"
        self.assertEqual(fs.search("как насчёт гулять", k=1, gender="female")[0][1], "го сходим")
        self.assertEqual(fs.search("как насчёт гулять", k=1, gender="male")[0][1], "давай вечером")

    def test_exclude_replies_is_case_and_space_insensitive(self):
        fs = self._fs([{"context": ["че делаешь"], "reply": ["лежу  тут"], "contact_key": "x"}])
        self.assertEqual(fs.search("че делаешь", k=3, exclude_replies={"Лежу тут"}), [])

    def test_fill_never_returns_work_or_formal(self):
        rows = [{"context": [f"тема {i}"], "reply": [f"обратная связь по заказу {i}"], "contact_key": "клиент"}
                for i in range(6)]
        rows += [{"context": ["совсем другое"], "reply": ["ахах ну да"], "contact_key": "друг"}]
        hits = self._fs(rows).search("абракадабра", k=5, fill=True)
        self.assertTrue(all("заказу" not in r for _c, r in hits))

    def test_block_header_and_slash_legend(self):
        fs = self._fs([{"context": ["привет"], "reply": ["привет привет", "как ты?"], "contact_key": "x"}])
        block = fs.block("привет", contact="y")
        self.assertIn("как ты реально отвечал", block.splitlines()[0])
        self.assertIn("отдельные сообщения", block.splitlines()[0])

    def test_block_renders_bubbles_with_slash(self):
        fs = self._fs([{"context": ["привет"], "reply": ["привет привет", "как ты?"], "contact_key": "x"}])
        block = fs.block("привет", contact="y")
        self.assertIn("→ привет привет / как ты?", block)

    def test_search_keeps_bubble_boundaries(self):
        fs = self._fs([{"context": ["привет"], "reply": ["привет  привет", "как ты?"], "contact_key": "x"}])
        self.assertEqual(fs.search("привет", k=1)[0][1], "привет привет\nкак ты?")
        self.assertEqual(fs.search("привет", k=1, fill=True)[0][1].count("\n"), 1)

    def test_block_header_is_treated_as_a_leak(self):
        fs = self._fs([{"context": ["привет"], "reply": ["привет"], "contact_key": "x"}])
        self.assertTrue(is_leak_reply(fs.block("привет", contact="y")))

    def test_up_to_four_bubbles_usable_five_not(self):
        fs = self._fs([
            {"context": ["что нового"], "reply": ["а", "б", "в", "г"], "contact_key": "x"},
            {"context": ["что нового"], "reply": ["а", "б", "в", "г", "д"], "contact_key": "x"},
        ])
        self.assertEqual(len(fs), 1)

    def test_own_name_of_contact_not_carried(self):
        fs = self._fs([{"context": ["привет"], "reply": ["привет машка"], "contact_key": "маша"}])
        self.assertEqual(len(fs), 0)


# ---------------------------------------------------------------- история и сводка
class HistoryPayloadTests(EngineBase):
    def _h(self, *pairs):
        return [{"role": r, "content": c} for r, c in pairs]

    def test_without_summary_roles_kept(self):
        out = self.engine._history_payload({}, self._h(("user", "привет"), ("assistant", "здарова")))
        self.assertEqual([m["role"] for m in out], ["user", "assistant"])

    def test_summary_is_prefix_not_a_fake_turn(self):
        out = self.engine._history_payload({"summary": "говорили про дот"}, self._h(("user", "привет")))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["role"], "user")
        self.assertTrue(out[0]["content"].startswith("[что было раньше в переписке: говорили про дот]"))
        self.assertTrue(out[0]["content"].endswith("привет"))

    def test_no_fake_ok_turn_anywhere(self):
        out = self.engine._history_payload(
            {"summary": "обсудили поездку"}, self._h(("user", "привет"), ("assistant", "здарова"), ("user", "как дела"))
        )
        self.assertEqual([m["role"] for m in out], ["user", "assistant", "user"])
        self.assertEqual(out[1]["content"], "здарова")
        self.assertEqual(sum("обсудили поездку" in m["content"] for m in out), 1)

    def test_summary_when_history_starts_with_assistant(self):
        out = self.engine._history_payload({"summary": "итог"}, self._h(("assistant", "я первый")))
        self.assertEqual([m["role"] for m in out], ["user", "assistant"])
        self.assertIn("итог", out[0]["content"])

    def test_summary_alone_when_history_empty(self):
        out = self.engine._history_payload({"summary": "итог"}, [])
        self.assertEqual(len(out), 1)
        self.assertIn("итог", out[0]["content"])

    def test_summary_never_calls_contact_assistant(self):
        out = self.engine._history_payload({"summary": "они обсуждали фильм"}, self._h(("user", "привет")))
        self.assertNotIn("ассистент", out[0]["content"].lower())

    def test_long_messages_trimmed_and_duplicates_dropped(self):
        out = self.engine._history_payload({}, self._h(("user", "а" * 400), ("user", "ха"), ("user", "ха")))
        self.assertLessEqual(len(out[0]["content"]), 281)
        self.assertEqual(len(out), 2)


class SummaryLabelTests(EngineBase):
    def test_summary_prompt_uses_ya_and_oni(self):
        self.chat()
        for i in range(10):
            self.store.add_message(200, "user", f"сообщение собеседника номер {i} про всякое", user_id=200, limit=40)
            self.store.add_message(200, "assistant", f"мой ответ номер {i} тоже про всякое", user_id=1, limit=40)
        self.llm.text = "обсудили всякое"
        self.engine._maybe_summarize(200)
        call = self.llm.calls[-1]
        blob = call["messages"][0]["content"]
        self.assertIn("они:", blob)
        self.assertIn("я:", blob)
        self.assertNotIn("assistant:", blob)
        self.assertNotIn("user:", blob)
        self.assertIn("владелец", call["system"])
        self.assertIn("не называй никого ассистентом", call["system"])
        self.assertEqual(self.store.get_chat(200)["summary"], "обсудили всякое")

    def test_short_dialog_is_not_summarized(self):
        self.chat()
        self.store.add_message(200, "user", "привет", user_id=200, limit=40)
        self.engine._maybe_summarize(200)
        self.assertFalse(self.llm.calls)


# ---------------------------------------------------------------- фильтры на пачках пузырей
class FiltersOnBubblesTests(unittest.TestCase):
    def test_greeting_echo_is_kept(self):
        from autoreply.business import strip_echo

        self.assertEqual(strip_echo("привет\nкак ты?", "привет"), "привет\nкак ты?")
        self.assertEqual(strip_echo("Привет привет", "Привет!"), "Привет привет")
        self.assertEqual(strip_echo("здарова\nчо как", "Здарова"), "здарова\nчо как")

    def test_non_greeting_echo_still_stripped(self):
        from autoreply.business import strip_echo

        self.assertEqual(strip_echo("хз, может усталость", "Хз"), "может усталость")

    def test_reciprocal_question_regex(self):
        from autoreply.business import RECIPROCAL_Q_RE

        for ok in ("ты как?", "а ты?", "сам как?", "сама как", "у тебя как?", "как ты?", "а ты как там?", "ты сам как)"):
            self.assertTrue(RECIPROCAL_Q_RE.match(ok), ok)
        for bad in ("как настроение?", "что случилось?", "ты как себя чувствуешь после всего этого?", "норм, ты как?",
                    "расскажи что случилось"):
            self.assertFalse(RECIPROCAL_Q_RE.match(bad), bad)

    def test_reciprocal_kept_once_when_asked_first(self):
        from autoreply.business import drop_survey

        self.assertEqual(drop_survey("норм\nа ты как", incoming="как дела?"), "норм\nа ты как")
        self.assertEqual(drop_survey("норм\nты как?\nсам как?", incoming="как дела?"), "норм\nты как?")

    def test_reciprocal_not_kept_when_already_asked_or_hurt(self):
        from autoreply.business import drop_survey

        self.assertEqual(drop_survey("норм\nа ты как", incoming="как дела?", last_bot="ты как?"), "норм")
        self.assertEqual(drop_survey("норм\nа ты как", incoming="как дела?", recent=["как ты?"]), "норм")
        self.assertEqual(drop_survey("жесть\nты как?", incoming="как дела, меня обидел один"), "жесть")

    def test_opening_question_after_bare_greeting_is_kept(self):
        from autoreply.business import drop_survey

        self.assertEqual(drop_survey("привет\nкак ты?", incoming="привет"), "привет\nкак ты?")
        self.assertEqual(drop_survey("привет\nкак ты?", incoming="привет", last_bot="как дела?"), "привет")

    def test_survey_questions_still_dropped(self):
        from autoreply.business import drop_survey

        self.assertEqual(drop_survey("ясно\nкак настроение?", incoming="как дела?"), "ясно")
        self.assertEqual(drop_survey("жесть\nчто случилось?", incoming="я устала"), "жесть")

    def test_questions_without_trigger_are_untouched(self):
        from autoreply.business import drop_survey

        self.assertEqual(drop_survey("го\nво сколько?", incoming="го в доту"), "го\nво сколько?")

    def test_single_line_with_comma_question_loses_only_the_mark(self):
        from autoreply.business import drop_survey

        self.assertEqual(drop_survey("норм, ты как?", incoming="как дела?"), "норм, ты как")

    def test_pushback_removed_for_girls_and_close(self):
        from autoreply.business import strip_pushback

        self.assertEqual(strip_pushback("ахах\nче ты несешь", "soft"), "ахах")
        self.assertEqual(strip_pushback("Че за бред\nЗачем тебе?", "close"), "Зачем тебе?")
        self.assertEqual(strip_pushback("чего ты несёшь", "soft"), "ахах")
        self.assertEqual(strip_pushback("не неси", "close"), "ахах")
        self.assertEqual(strip_pushback("ты че охуела", "close"), "ахах")

    def test_pushback_untouched_for_other_registers_and_normal_text(self):
        from autoreply.business import strip_pushback

        self.assertEqual(strip_pushback("ахах\nче ты несешь", "street"), "ахах\nче ты несешь")
        self.assertEqual(strip_pushback("ахах\nче ты несешь", "dry"), "ахах\nче ты несешь")
        self.assertEqual(strip_pushback("норм\nчто делаешь", "soft"), "норм\nчто делаешь")
        self.assertEqual(strip_pushback("", "soft"), "")
        self.assertEqual(strip_pushback("че как", ""), "че как")

    def test_pushback_catches_dich_and_khren(self):
        from autoreply.business import strip_pushback

        self.assertEqual(strip_pushback("Че за дичь\nахах", "close"), "ахах")
        self.assertEqual(strip_pushback("чё за хрень\nа я думал ты спишь", "soft"), "а я думал ты спишь")

    def test_filler_bubble_dropped_next_to_real_content(self):
        from autoreply.business import strip_filler_bubbles

        self.assertEqual(strip_filler_bubbles("Ну бывает\nа у меня тоже глючит"), "а у меня тоже глючит")
        self.assertEqual(strip_filler_bubbles("ахах\nтипа того"), "ахах")
        self.assertEqual(strip_filler_bubbles("Жесть конечно\nбля\nпиздец"), "бля\nпиздец")

    def test_lone_filler_and_real_words_untouched(self):
        from autoreply.business import strip_filler_bubbles

        self.assertEqual(strip_filler_bubbles("бывает"), "бывает")
        self.assertEqual(strip_filler_bubbles("бывает\nжиза"), "бывает\nжиза")
        self.assertEqual(strip_filler_bubbles("понял\nокей"), "понял\nокей")
        self.assertEqual(strip_filler_bubbles("ну да\nбывает такое"), "ну да\nбывает такое")
        self.assertEqual(strip_filler_bubbles(""), "")

    def test_casual_lowercase_only_in_casual_registers_and_safe_words(self):
        from autoreply.business import casual_lowercase

        for register in ("dry", "family", ""):
            self.assertEqual(casual_lowercase("Ну да, понятно", register), "Ну да, понятно")
        self.assertEqual(casual_lowercase("Маша привет", "close"), "Маша привет")
        self.assertEqual(casual_lowercase("Я дома", "close"), "Я дома")
        self.assertEqual(casual_lowercase("", "close"), "")

    def test_casual_lowercase_share_is_moderate_and_stable(self):
        from autoreply.business import casual_lowercase

        samples = [f"Ну да {i} раз" for i in range(200)]
        out = [casual_lowercase(s, "close") for s in samples]
        lowered = sum(1 for o in out if o[0] == "н")
        self.assertTrue(40 <= lowered <= 110, lowered)
        self.assertEqual(out, [casual_lowercase(s, "close") for s in samples])
        self.assertTrue(all(o.lower() == s.lower() for o, s in zip(out, samples)))

    def test_killjoy_keeps_other_bubbles(self):
        from autoreply.business import strip_killjoy

        self.assertEqual(strip_killjoy("ахах\nдавай лучше поспим\nну ты даёшь"), "ахах\nну ты даёшь")

    def test_polish_keeps_bubbles(self):
        from autoreply.critic import polish_draft

        out = polish_draft("ахах\nпиздец\nну ты даёшь", gender="female", register="close", recent=[], allow_long=False, name="Лера")
        self.assertEqual(out.splitlines(), ["ахах", "пиздец", "ну ты даёшь"])

    def test_critic_does_not_flag_short_bubbles_as_long(self):
        from autoreply.critic import critic_issues

        issues = critic_issues("лежу\nсмотрю че нить\nскучаю", gender="female", register="close", recent=[], incoming="че делаешь")
        self.assertNotIn("long", issues)

    def test_invented_plans_still_replaced_in_bubbles(self):
        from autoreply.business import strip_invented

        self.assertEqual(strip_invented("жду тебя там\nгоу", "Сегодня будем?"), "ща гляну")

    def test_finalize_keeps_clean_bubbles(self):
        from autoreply.business import finalize_style

        out = finalize_style("ахах\nпиздец\nну ты даёшь", "смотри че нашёл", "close", regen=lambda h: "x", recent=[])
        self.assertEqual(out.splitlines(), ["ахах", "пиздец", "ну ты даёшь"])

    def test_chain_to_burst_end_to_end(self):
        from autoreply.business import drop_survey, strip_echo, strip_invented, strip_killjoy

        d = "привет\nкак ты?"
        d = strip_killjoy(d)
        d = strip_echo(d, "привет")
        d = drop_survey(d, incoming="привет", last_bot="", recent=[])
        d = strip_invented(d, "привет")
        self.assertEqual(burst_chat(d), ["привет", "как ты?"])


# ---------------------------------------------------------------- промпт и конвейер
class PersonaLockTests(unittest.TestCase):
    def test_asks_for_short_bubbles_not_one_line(self):
        self.assertNotIn("Одна короткая реплика", PERSONA_LOCK)
        self.assertIn("1-3 коротких сообщения подряд", PERSONA_LOCK)
        self.assertIn("без точки в конце", PERSONA_LOCK)

    def test_banter_and_filler_rules_present(self):
        for phrase in ("подыграй", "чего ты несёшь", "типа того", "жесть конечно"):
            self.assertIn(phrase, PERSONA_LOCK)

    def test_old_hard_rules_still_there(self):
        for phrase in ("Запрещено: бот, ИИ", "Не выдумывай работу", "Бате без мата"):
            self.assertIn(phrase, PERSONA_LOCK)


class PipelineBubbleTests(EngineBase):
    def test_multiline_model_answer_is_sent_as_several_messages(self):
        self.llm.text = "привет привет\nкак ты?"
        self.engine.handle_update(business_msg("привет", chat_id=201, user_id=201, message_id=40))
        self.assertEqual(self.texts(), ["привет привет", "как ты?"])

    def test_slash_answer_is_sent_as_several_messages(self):
        self.llm.text = "ахах / ну ты даёшь"
        self.engine.handle_update(business_msg("смотри че нашла", chat_id=202, user_id=202, message_id=41))
        self.assertEqual(len(self.texts()), 2)

    def test_single_line_answer_is_one_message(self):
        self.llm.text = "норм"
        self.engine.handle_update(business_msg("как дела", chat_id=203, user_id=203, message_id=42))
        self.assertEqual(self.texts(), ["норм"])

    def test_prompt_lists_bubble_instruction(self):
        self.engine.handle_update(business_msg("привет", chat_id=204, user_id=204, message_id=43))
        self.assertIn("1-3 коротких сообщения подряд", self.llm.calls[-1]["system"])

    def test_history_keeps_whole_answer_as_one_assistant_entry(self):
        self.llm.text = "а\nб"
        self.engine.handle_update(business_msg("привет", chat_id=205, user_id=205, message_id=44))
        mine = [m["content"] for m in self.store.history(205, 12) if m["role"] == "assistant"]
        self.assertEqual(mine, ["а\nб"])


if __name__ == "__main__":
    unittest.main()
