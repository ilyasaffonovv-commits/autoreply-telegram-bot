"""Dot-commands (".coin", ".bio …") typed by the owner in their own Business chats."""
from __future__ import annotations

import random
import re
import tempfile
import time
import unittest
from pathlib import Path

from autoreply.dotcmds import (
    ANIMATION_FRAMES,
    DOSSIER_ADDRESSES,
    DOSSIER_PASSWORDS,
    FACTS,
    FIGURE_BG,
    FIGURE_HEARTS,
    GHOUL_DELAYS,
    GHOUL_JUMPS,
    GHOUL_START,
    HEART_SHAPE,
    PICKUPS,
    TYPING_MAX,
    bomb_frames,
    coin_frames,
    fire_frames,
    ghoul_frames,
    hack_frames,
    hearts_frames,
    load_frames,
    parse_dot,
    run_dot,
    typewriter_frames,
)
from autoreply.storage import Store
from tests.fakes import FakeLLM, FakeTelegram, business_msg, user_msg
from tests.test_business import make_engine

OWNER = 1
CHAT = 200


class DotParseTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_dot(".coin"), ("coin", ""))
        self.assertEqual(parse_dot(".Dice 20"), ("dice", "20"))
        self.assertEqual(parse_dot("  .choose а | б "), ("choose", "а | б"))
        for text in ("...", ". coin", "привет .coin", "coin", "", ".", ".c"):
            self.assertIsNone(parse_dot(text), text)

    def test_unknown_command_is_none(self):
        self.assertIsNone(run_dot("doxing", ""))
        self.assertIsNone(run_dot("send", "x"))
        self.assertIsNone(run_dot("абракадабра", "привет"))

    def test_results_are_sane(self):
        r = random.Random(1)
        self.assertIn(run_dot("coin", "", r).animation[-1], ("🪙 Орёл", "🪙 Решка"))
        self.assertEqual(run_dot("dice", "", r).dice, "🎲")  # no number: Telegram's own rolling dice
        self.assertRegex(run_dot("dice", "20", r).chat_text, r"^🎲 \d+ \(из 20\)$")
        self.assertIsNotNone(run_dot("dice", "abc", r).owner_note)
        self.assertIsNotNone(run_dot("dice", "1", r).owner_note)
        self.assertIn("против", run_dot("rps", "камень", r).chat_text)
        self.assertIsNotNone(run_dot("rps", "x", r).owner_note)
        self.assertIn(run_dot("choose", "пицца | суши", r).chat_text.split(": ")[1], ("пицца", "суши"))
        self.assertIsNotNone(run_dot("choose", "одно", r).owner_note)
        ball = run_dot("ball", "Вопрос?", r).animation
        self.assertIn("Вопрос?", ball[-1])
        self.assertEqual(len(set(ball)), len(ball))
        self.assertIsNotNone(run_dot("ball", "", r).owner_note)
        self.assertRegex(run_dot("love", "Аней", r).chat_text, r"Аней: \d+%")

    def test_profile_limits(self):
        self.assertEqual(run_dot("bio", "привет").profile, ("bio", "привет"))
        self.assertEqual(run_dot("bio", "clear").profile, ("bio", ""))
        self.assertIsNotNone(run_dot("bio", "я" * 141).owner_note)
        self.assertEqual(run_dot("name", "Иван Петров").profile, ("name", "Иван Петров"))
        self.assertIsNotNone(run_dot("name", "").owner_note)


class DotFunTests(unittest.TestCase):
    def test_ghoul_has_captions_and_speeds_up_to_the_end_in_ten_edits(self):
        frames = ghoul_frames()
        self.assertEqual(len(frames), len(GHOUL_JUMPS) + 1)  # 10 counting frames and the finale: 10 edits
        self.assertIn("😶", frames[0])  # a caption on every frame
        self.assertIn("1000 − 7 = 993", frames[0])
        self.assertIn("993 − 7 = 986", frames[1])
        self.assertIn("13 − 7 = 6", frames[-2])  # 1000 = 7·142 + 6, so the row ends on 6
        self.assertIn("ГУЛЬ", frames[-1])
        self.assertIn("0", frames[-1])
        self.assertEqual(len(set(frames)), len(frames))  # Telegram refuses an edit that changes nothing
        self.assertEqual(GHOUL_START - 7 * sum(GHOUL_JUMPS), 6)
        self.assertEqual(list(GHOUL_JUMPS), sorted(GHOUL_JUMPS))  # every frame jumps at least as far as the last
        self.assertGreater(GHOUL_JUMPS[-1], 10 * GHOUL_JUMPS[0])
        for frame in frames[:-1]:
            a, b = map(int, re.search(r"(\d+) − 7 = (\d+)", frame).groups())
            self.assertEqual(a - 7, b)
        self.assertEqual(len(GHOUL_DELAYS), len(frames) - 1)
        self.assertEqual(run_dot("гуль", "").delays, GHOUL_DELAYS)

    def test_short_animations_never_repeat_a_frame(self):
        r = random.Random(1)
        for frames in (bomb_frames(), load_frames(), load_frames("Скачиваю"), hack_frames(rng=r), hack_frames("Марса", r),
                       coin_frames("Орёл")):
            self.assertLessEqual(len(frames), ANIMATION_FRAMES + 1)
            self.assertEqual(len(set(frames)), len(frames))
        self.assertTrue(bomb_frames()[-1].startswith("💥"))
        self.assertIn("0%", load_frames()[0])
        self.assertIn("100%", load_frames()[-1])
        self.assertIn("Марса", hack_frames("Марса")[0])
        self.assertIn("Всё выдумано", hack_frames()[-1])
        self.assertEqual(run_dot("хакер", "", random.Random(5)).animation, hack_frames("Пентагон", random.Random(5)))
        self.assertEqual(run_dot("загрузка", "Тест").animation, load_frames("Тест"))

    def test_fake_hack_looks_like_a_terminal_and_never_uses_a_real_address(self):
        frames = hack_frames("Пентагон", random.Random(2))
        self.assertGreaterEqual(len(frames), 10)
        self.assertRegex(frames[0], r"203\.0\.113\.\d+")  # documentation range, not a real host
        self.assertLess(len(frames[0]), len(frames[-2]))  # the log grows
        self.assertIn("100%", frames[-1])
        self.assertIn("ВЗЛОМ", frames[0])

    def test_fake_dossier_is_obviously_absurd_and_says_so(self):
        for seed in range(30):
            last = hack_frames("Аня", random.Random(seed))[-1]
            self.assertIn("Имя: Аня", last)
            self.assertIn("Всё выдумано", last)  # the joke is always labelled as one
            self.assertRegex(last, r"IP: 203\.0\.113\.\d+")  # documentation range, never a real host
            self.assertTrue(any(addr in last for addr in DOSSIER_ADDRESSES))
            self.assertTrue(any(pw in last for pw in DOSSIER_PASSWORDS))
        for addr in DOSSIER_ADDRESSES:  # nothing that could pass for a real street address with a house number in a real city
            self.assertNotRegex(addr, r"(?i)\b(москва|киев|минск|спб|санкт|алматы|ташкент|баку|ереван|тбилиси)\b")
        # the data is made up, so it never depends on who is being "hacked": same seed, same dossier body
        a = hack_frames("Аня", random.Random(7))[-1].split("Имя:")[1].split("\n", 1)[1]
        b = hack_frames("Борис", random.Random(7))[-1].split("Имя:")[1].split("\n", 1)[1]
        self.assertEqual(a, b)

    def test_heart_is_drawn_with_hearts_and_changes_colour_in_twelve_frames(self):
        frames = hearts_frames()
        self.assertEqual(len(frames), ANIMATION_FRAMES)
        self.assertEqual(len(set(frames)), len(frames))
        for frame in frames:
            shape = []
            for line in frame.split("\n"):
                for heart in FIGURE_HEARTS:
                    line = line.replace(heart, "X")
                shape.append(line.replace(FIGURE_BG, "."))
            self.assertEqual(tuple(shape), HEART_SHAPE)  # always the same heart, only the colours move
        self.assertTrue(all("❤️" in line for line in frames[-1].split("\n")[:4]))  # the finale is plain red
        self.assertEqual(frames[-1].count("🧡"), 0)

    def test_fire_grows_flickers_and_ends_with_a_caption(self):
        frames = fire_frames()
        self.assertEqual(len(frames), ANIMATION_FRAMES)
        self.assertEqual(len(set(frames)), len(frames))
        first = frames[0].split("\n")
        self.assertEqual(len(first), 5)
        self.assertEqual(frames[0].count("🔥"), 1)  # a single flame at the bottom...
        self.assertEqual(frames[4].count("🔥"), 25)  # ...grows to the pyramid 1+3+5+7+9
        self.assertIn("☄️", frames[5])
        self.assertIn("💥", frames[10])
        self.assertIn("ЖАРКО", frames[-1])

    def test_typewriter_grows_to_the_full_text(self):
        text = "Привет, как дела? Это длинный текст для проверки."
        frames = typewriter_frames(text)
        self.assertLessEqual(len(frames), ANIMATION_FRAMES)
        self.assertEqual(frames[-1], text)
        self.assertTrue(frames[0].endswith("▌"))
        self.assertEqual(len(set(frames)), len(frames))
        self.assertEqual(typewriter_frames("я"), ["я"])
        self.assertIsNotNone(run_dot("печать", "").owner_note)
        self.assertEqual(run_dot("печать", text).animation, frames)

    def test_native_dice_commands(self):
        for name, emoji in (("слот", "🎰"), ("дартс", "🎯"), ("баскет", "🏀"), ("футбол", "⚽"), ("боулинг", "🎳")):
            self.assertEqual(run_dot(name, "").dice, emoji, name)
        self.assertEqual(run_dot("slot", "").dice, "🎰")

    def test_canned_phrases(self):
        r = random.Random(3)
        self.assertIn("Аня", run_dot("комплимент", "Аня", r).chat_text)
        self.assertTrue(run_dot("комплимент", "", r).chat_text)
        self.assertTrue(any(p in run_dot("подкат", "", r).chat_text for p in PICKUPS))
        self.assertTrue(any(f in run_dot("факт", "", r).chat_text for f in FACTS))
        self.assertIn("Лев", run_dot("гороскоп", "Лев", r).chat_text)

    def test_rotate_parsing(self):
        self.assertEqual(run_dot("ротация", "а | б | в").rotate, ["а", "б", "в"])
        self.assertEqual(run_dot("статус", "а|б").rotate, ["а", "б"])
        self.assertTrue(run_dot("ротация", "стоп").rotate_stop)
        self.assertTrue(run_dot("rotate", "off").rotate_stop)
        self.assertIsNotNone(run_dot("ротация", "один").owner_note)
        self.assertIsNotNone(run_dot("ротация", "").owner_note)
        self.assertIsNotNone(run_dot("ротация", " | ".join("x" * 5 for _ in range(7))).owner_note)
        self.assertIsNotNone(run_dot("ротация", "а | " + "я" * 141).owner_note)

    def test_help_lists_the_new_commands(self):
        note = run_dot("помощь", "").owner_note
        for word in (".гуль", ".стоп", ".хакер", ".печать", ".слот", ".казино", ".комплимент", ".ротация", ".автобио"):
            self.assertIn(word, note)
        self.assertEqual(run_dot("казик", "").dice, "🎰")
        self.assertEqual(run_dot("автобио", "а | б").rotate, ["а", "б"])


class DotEngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "t.db")
        self.tg = FakeTelegram()
        self.engine = make_engine(self.store, self.tg, FakeLLM("ок"), owner_id=OWNER, dry_run=True)
        self.engine.set_global_auto(False)
        self._mid = 1000

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def mid(self):
        self._mid += 1
        return self._mid

    def owner_types(self, text, **kw):
        return self.engine.handle_update(business_msg(text, from_owner=True, message_id=self.mid(), **kw))

    def in_chat(self):
        return [s for s in self.tg.sent if s["chat_id"] == CHAT]

    def to_owner(self):
        return [s for s in self.tg.sent if s["chat_id"] == OWNER]

    def test_answer_is_sent_to_the_chat_in_owners_name_and_command_removed(self):
        r = self.owner_types(".ping")
        self.assertEqual(r["action"], "dot:ping")
        (msg,) = self.in_chat()
        self.assertEqual(msg["text"], "🏓 понг")
        self.assertEqual(msg["business_connection_id"], "bc-1")
        self.assertEqual(self.tg.deleted_business, [("bc-1", [self._mid])])

    def test_help_and_usage_go_only_to_the_owner(self):
        self.owner_types(".help")
        self.owner_types(".dice abc")
        self.assertEqual(self.in_chat(), [])
        self.assertIn(".coin", self.to_owner()[0]["text"])
        self.assertEqual(len(self.to_owner()), 2)

    def test_contact_cannot_run_commands(self):
        r = self.engine.handle_update(business_msg(".coin", message_id=self.mid()))
        self.assertFalse(r["action"].startswith("dot"))
        self.assertEqual(self.in_chat(), [])
        self.assertFalse(getattr(self.tg, "deleted_business", []))

    def test_bots_own_echo_is_not_a_command(self):
        r = self.engine.handle_update(business_msg(".coin", echo=True, message_id=self.mid()))
        self.assertFalse(r["action"].startswith("dot"))
        self.assertEqual(self.in_chat(), [])

    def test_unknown_dot_text_is_a_normal_message(self):
        for text in (".doxing", "...", ".send 1000", ".абракадабра привет", ".унизить"):
            r = self.owner_types(text)
            self.assertFalse(r["action"].startswith("dot"), text)
        self.assertEqual(self.in_chat(), [])

    def test_foreign_connection_cannot_run_commands(self):
        self.tg.connections["evil"] = {"id": "evil", "user": {"id": 99}, "user_chat_id": 99, "is_enabled": True}
        r = self.owner_types(".coin", conn_id="evil")
        self.assertEqual(r["action"], "unknown_connection")
        self.assertEqual(self.in_chat(), [])

    def test_bio_and_name_change_the_profile_and_tell_only_the_owner(self):
        self.owner_types(".bio всем привет")
        self.owner_types(".bio clear")
        self.owner_types(".name Иван Петров")
        self.assertEqual(
            self.tg.profile_calls,
            [("bio", "bc-1", "всем привет"), ("bio", "bc-1", ""), ("name", "bc-1", "Иван", "Петров")],
        )
        self.assertEqual(self.in_chat(), [])
        self.assertEqual(len(self.to_owner()), 3)

    def test_too_long_bio_changes_nothing(self):
        self.owner_types(".bio " + "я" * 141)
        self.assertFalse(getattr(self.tg, "profile_calls", []))
        self.assertIn("140", self.to_owner()[0]["text"])

    def test_profile_failure_is_reported_to_the_owner(self):
        def boom(*_a, **_k):
            raise RuntimeError("no right")

        self.tg.set_business_bio = boom
        self.owner_types(".bio x")
        self.assertIn("управление профилем", self.to_owner()[-1]["text"])

    def test_gpt_answers_in_the_background(self):
        self.owner_types(".gpt сколько будет два плюс два")
        for _ in range(60):
            if self.in_chat():
                break
            time.sleep(0.05)
        (msg,) = self.in_chat()
        self.assertEqual(msg["text"], "ок")

    def test_command_still_answers_when_it_cannot_be_deleted(self):
        self.tg.raise_on_delete = True
        r = self.owner_types(".ping")
        self.assertEqual(r["action"], "dot:ping")
        self.assertEqual([s["text"] for s in self.in_chat()], ["🏓 понг"])

    def test_dot_off_switch(self):
        self.engine.handle_update(user_msg("/dot off", chat_id=OWNER, user_id=OWNER, message_id=1))
        self.assertIn("OFF", self.tg.sent[-1]["text"])
        r = self.owner_types(".ping")
        self.assertFalse(r["action"].startswith("dot"))
        self.assertEqual(self.in_chat(), [])
        self.engine.handle_update(user_msg("/dot on", chat_id=OWNER, user_id=OWNER, message_id=2))
        self.assertEqual(self.owner_types(".ping")["action"], "dot:ping")

    def test_stranger_cannot_switch_it(self):
        before = len(self.tg.sent)
        self.engine.handle_update(user_msg("/dot off", chat_id=777, user_id=777, message_id=3))
        self.assertTrue(self.engine.dot_enabled())
        self.assertEqual(len(self.tg.sent), before + 1)  # only the "service bot" notice, no state change

    def test_rate_limit(self):
        actions = [self.owner_types(".ping")["action"] for _ in range(self.engine.DOT_LIMIT + 2)]
        self.assertEqual(actions[: self.engine.DOT_LIMIT], ["dot:ping"] * self.engine.DOT_LIMIT)
        self.assertEqual(actions[self.engine.DOT_LIMIT :], ["dot_rate_limited"] * 2)
        self.assertEqual(len(self.in_chat()), self.engine.DOT_LIMIT)

    def test_arguments_never_reach_the_event_log(self):
        self.owner_types(".love секретный-вопрос-777")
        self.owner_types(".bio секретное-био-888")
        blob = " ".join(str(e.get("message")) for e in self.store.recent_events(200))
        self.assertNotIn("секретный-вопрос-777", blob)
        self.assertNotIn("секретное-био-888", blob)


class DotAnimationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "t.db")
        self.tg = FakeTelegram()
        self.engine = make_engine(self.store, self.tg, FakeLLM("ок"), owner_id=OWNER, dry_run=True)
        self.engine.set_global_auto(False)
        self.engine.DOT_STEP_SEC = 0.0
        self.engine.DOT_TYPING_PULSE = 0.05
        self._mid = 2000

    def tearDown(self):
        if self.engine._rotor_stop is not None:
            self.engine._rotor_stop.set()
        self.wait_idle()
        self.store.close()
        self.tmp.cleanup()

    def wait_until(self, cond, seconds=5.0):
        end = time.time() + seconds
        while time.time() < end:
            if cond():
                return
            time.sleep(0.01)
        self.fail("condition not reached")

    def bio_calls(self):
        return [c for c in getattr(self.tg, "profile_calls", []) if c[0] == "bio"]

    def wait_idle(self):
        for _ in range(200):
            with self.engine._dot_lock:
                if not self.engine._dot_busy:
                    return
            time.sleep(0.02)
        self.fail("dot job did not finish")

    def owner_types(self, text):
        self._mid += 1
        return self.engine.handle_update(business_msg(text, from_owner=True, message_id=self._mid))

    def test_hearts_is_one_message_edited_eleven_times(self):
        r = self.owner_types(".сердца")
        self.assertEqual(r["action"], "dot:hearts")
        self.wait_idle()
        sent = [s for s in self.tg.sent if s["chat_id"] == CHAT]
        self.assertEqual(len(sent), 1)
        edits = self.tg.edits
        self.assertEqual(len(edits), ANIMATION_FRAMES - 1)
        self.assertEqual({e[1] for e in edits}, {sent_id(self.tg, sent[0])})
        frames = [sent[0]["text"]] + [e[2] for e in edits]
        self.assertEqual(len(set(frames)), ANIMATION_FRAMES)  # every frame differs, or Telegram refuses the edit
        self.assertTrue(all(e[3] == "bc-1" for e in edits))
        self.assertEqual(self.tg.deleted_business, [("bc-1", [self._mid])])

    def test_english_alias_and_other_animations(self):
        for text in (".hearts", ".луна", ".moon", ".часы", ".clock"):
            self.assertTrue(self.owner_types(text)["action"].startswith("dot:"), text)
            self.wait_idle()
        self.assertEqual(len(self.tg.edits), 5 * (ANIMATION_FRAMES - 1))

    def test_second_animation_in_the_same_chat_waits(self):
        self.engine.DOT_STEP_SEC = 0.05
        self.owner_types(".сердца")
        r = self.owner_types(".луна")
        self.assertEqual(r["action"], "dot_busy")
        self.wait_idle()
        self.assertEqual(len([s for s in self.tg.sent if s["chat_id"] == CHAT]), 1)

    def test_animation_stops_quietly_when_telegram_refuses_edits(self):
        self.tg.raise_on_edit = True
        self.owner_types(".сердца")
        self.wait_idle()
        self.assertIn("Анимация остановилась", self.tg.sent[-1]["text"])
        self.assertEqual(self.tg.sent[-1]["chat_id"], OWNER)

    def test_typing_indicator_for_a_second(self):
        r = self.owner_types(".печатает 1")
        self.assertEqual(r["action"], "dot:typing")
        self.wait_idle()
        acts = [a for a in self.tg.actions if a[1] == "typing" and a[2] == "bc-1"]
        self.assertGreaterEqual(len(acts), 2)
        self.assertEqual([s for s in self.tg.sent if s["chat_id"] == CHAT], [])

    def test_online_is_honest_about_what_it_does(self):
        self.owner_types(".онлайн 1")
        self.wait_idle()
        note = [s for s in self.tg.sent if s["chat_id"] == OWNER][0]["text"]
        self.assertIn("не может", note)
        self.assertTrue(any(a[1] == "typing" for a in self.tg.actions))

    def test_rec_uses_the_voice_action(self):
        self.owner_types(".запись 1")
        self.wait_idle()
        self.assertTrue(any(a[1] == "record_voice" for a in self.tg.actions))

    def test_typing_seconds_are_capped(self):
        self.assertEqual(run_dot("typing", "9999").typing, ("typing", TYPING_MAX))
        self.assertEqual(run_dot("typing", "").typing, ("typing", 20))
        self.assertIsNotNone(run_dot("typing", "abc").owner_note)

    def test_ghoul_is_one_message_edited_to_the_end(self):
        r = self.owner_types(".гуль")
        self.assertEqual(r["action"], "dot:ghoul")
        self.wait_idle()
        sent = [s for s in self.tg.sent if s["chat_id"] == CHAT]
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["text"], ghoul_frames()[0])
        self.assertIn("1000 − 7 = 993", sent[0]["text"])
        self.assertEqual(len(self.tg.edits), len(GHOUL_JUMPS))  # ten edits, about eleven seconds on the real clock
        self.assertEqual({e[1] for e in self.tg.edits}, {sent_id(self.tg, sent[0])})
        self.assertIn("ГУЛЬ", self.tg.edits[-1][2])
        self.assertEqual(self.tg.deleted_business, [("bc-1", [self._mid])])

    def test_ghoul_pauses_follow_the_per_frame_delays(self):
        sleeps = []
        self.engine.DOT_STEP_SEC = 0.5
        self.engine._dot_sleep = lambda chat_id, seconds: sleeps.append(seconds) or False
        self.owner_types(".гуль")
        self.wait_idle()
        self.assertEqual(sleeps, [0.5 * d for d in GHOUL_DELAYS])
        self.assertLess(sum(sleeps), 13)  # the whole count takes about ten seconds, not three minutes

    def test_stop_ends_a_running_animation_and_removes_the_command(self):
        self.engine.DOT_STEP_SEC = 0.15
        self.owner_types(".гуль")
        self.wait_until(lambda: len(getattr(self.tg, "edits", [])) >= 3)
        stop_mid = self._mid + 1
        r = self.owner_types(".стоп")
        self.assertEqual(r["action"], "dot:stop")
        self.wait_idle()
        done = len(self.tg.edits)
        self.assertLess(done, len(ghoul_frames()) - 1)
        time.sleep(0.1)
        self.assertEqual(len(self.tg.edits), done)  # really stopped
        self.assertIn(("bc-1", [stop_mid]), self.tg.deleted_business)
        self.assertEqual(self.engine._dot_stop, set())  # the next animation starts clean
        self.engine.DOT_STEP_SEC = 0.0
        self.owner_types(".луна")
        self.wait_idle()
        self.assertEqual(len(self.tg.edits), done + ANIMATION_FRAMES - 1)

    def test_coin_flips_in_one_message_and_ends_on_a_side(self):
        r = self.owner_types(".coin")
        self.assertEqual(r["action"], "dot:coin")
        self.wait_idle()
        sent = [s for s in self.tg.sent if s["chat_id"] == CHAT]
        self.assertEqual(len(sent), 1)
        self.assertEqual(len(self.tg.edits), 3)
        self.assertIn(self.tg.edits[-1][2], ("🪙 Орёл", "🪙 Решка"))
        self.assertEqual(self.tg.deleted_business, [("bc-1", [self._mid])])

    def test_ball_shakes_then_answers_and_keeps_the_question(self):
        self.owner_types(".шар Будет ли хорошо?")
        self.wait_idle()
        self.assertEqual(len(self.tg.edits), 2)
        self.assertIn("Будет ли хорошо?", self.tg.edits[-1][2])
        self.owner_types(".шар")  # no question: only a hint for the owner, nothing in the chat
        self.assertEqual(len([s for s in self.tg.sent if s["chat_id"] == CHAT]), 1)
        self.assertIn("Формат", self.tg.sent[-1]["text"])

    def test_plain_dice_is_the_native_rolling_one_and_dice_with_a_number_is_text(self):
        self.owner_types(".кубик")
        self.owner_types(".кубик 20")
        self.owner_types(".казино")
        self.assertEqual([s.get("dice") for s in self.tg.sent if s["chat_id"] == CHAT][::2], ["🎲", "🎰"])
        self.assertRegex([s["text"] for s in self.tg.sent if s["chat_id"] == CHAT and s.get("text")][0], r"из 20")

    def test_fire_and_hack_are_one_edited_message_each(self):
        self.owner_types(".огонь")
        self.wait_idle()
        self.assertEqual(len(self.tg.edits), len(fire_frames()) - 1)
        self.owner_types(".хакер Марс")
        self.wait_idle()
        hack = [e for e in self.tg.edits if "ВЗЛОМ" in e[2]]
        self.assertGreaterEqual(len(hack), 9)
        self.assertEqual(len({e[2] for e in hack}), len(hack))  # no repeated frame, or Telegram would refuse the edit

    def test_stop_with_nothing_running_says_so(self):
        self.owner_types(".стоп")
        self.assertIn("ничего не идёт", self.tg.sent[-1]["text"])
        self.assertEqual(self.tg.sent[-1]["chat_id"], OWNER)
        self.assertEqual(self.engine._dot_stop, set())

    def test_native_dice_goes_to_the_chat_in_the_owners_name(self):
        r = self.owner_types(".слот")
        self.assertEqual(r["action"], "dot:slot")
        dice = [s for s in self.tg.sent if s.get("dice")]
        self.assertEqual(dice, [{"chat_id": CHAT, "dice": "🎰", "business_connection_id": "bc-1"}])
        self.assertEqual(self.tg.deleted_business, [("bc-1", [self._mid])])

    def test_dice_failure_is_reported_to_the_owner_only(self):
        def boom(*a, **k):
            raise RuntimeError("no rights")

        self.tg.send_dice = boom
        self.owner_types(".дартс")
        self.assertEqual(self.tg.sent[-1]["chat_id"], OWNER)
        self.assertIn("кубик", self.tg.sent[-1]["text"])

    def test_typewriter_and_hack_use_one_edited_message(self):
        self.owner_types(".печать Привет, это проверка бегущего текста")
        self.wait_idle()
        sent = [s for s in self.tg.sent if s["chat_id"] == CHAT]
        self.assertEqual(len(sent), 1)
        self.assertEqual(self.tg.edits[-1][2], "Привет, это проверка бегущего текста")
        self.owner_types(".хакер Марс")
        self.wait_idle()
        self.assertIn("Марс", [s for s in self.tg.sent if s["chat_id"] == CHAT][1]["text"])
        self.assertIn("Всё выдумано", self.tg.edits[-1][2])

    def test_hack_without_target_uses_only_the_contacts_first_name(self):
        self.owner_types(".хакер")
        self.wait_idle()
        first = [s for s in self.tg.sent if s["chat_id"] == CHAT][-1]["text"]
        self.assertIn("ВЗЛОМ · Alex", first)  # business_msg()'s default contact is "Alex"
        last = self.tg.edits[-1][2]
        self.assertIn("Имя: Alex", last)
        self.assertIn("Всё выдумано", last)
        self.assertNotIn("contact", last)  # the @username never ends up in the dossier
        blob = " ".join(str(e.get("message")) for e in self.store.recent_events(200))
        self.assertNotIn("Alex", blob)  # the name is not logged either

    def test_hack_with_explicit_target_and_without_a_first_name(self):
        self.owner_types(".хакер Марс")
        self.wait_idle()
        self.assertIn("ВЗЛОМ · Марс", [s for s in self.tg.sent if s["chat_id"] == CHAT][-1]["text"])
        self.assertIn("Имя: Марс", self.tg.edits[-1][2])
        self._mid += 1
        update = business_msg(".хакер", from_owner=True, message_id=self._mid)
        update["business_message"]["chat"].pop("first_name")
        self.engine.handle_update(update)
        self.wait_idle()
        self.assertIn("ВЗЛОМ · Пентагон", [s for s in self.tg.sent if s["chat_id"] == CHAT][-1]["text"])

    def test_fun_command_arguments_are_not_logged(self):
        self.owner_types(".печать секретный-текст-555")
        self.owner_types(".ротация секретное-био-111 | секретное-био-222")
        self.wait_idle()
        self.engine._rotor_stop.set()
        blob = " ".join(str(e.get("message")) for e in self.store.recent_events(200))
        for word in ("секретный-текст-555", "секретное-био-111", "секретное-био-222"):
            self.assertNotIn(word, blob)

    def test_rotation_cycles_the_bio_and_stops_on_command(self):
        self.engine.ROTATE_SEC = 0.03
        r = self.owner_types(".ротация первый | второй {time}")
        self.assertEqual(r["action"], "dot:rotate")
        self.wait_until(lambda: len(self.bio_calls()) >= 4)
        texts = [c[2] for c in self.bio_calls()]
        self.assertTrue(all(c[1] == "bc-1" for c in self.bio_calls()))
        self.assertEqual(texts[0], "первый")
        self.assertRegex(texts[1], r"^второй \d\d:\d\d$")
        self.assertEqual(texts[2], "первый")
        self.owner_types(".ротация стоп")
        self.assertIn("остановлена", self.tg.sent[-1]["text"])
        time.sleep(0.15)
        done = len(self.bio_calls())
        time.sleep(0.15)
        self.assertEqual(len(self.bio_calls()), done)
        self.assertIsNone(self.engine._rotor_stop)

    def test_rotation_stops_by_itself_after_the_cap(self):
        self.engine.ROTATE_SEC = 0.01
        self.engine.ROTATE_MAX_CHANGES = 3
        self.owner_types(".ротация а | б")
        self.wait_until(lambda: any("закончилась" in str(s.get("text")) for s in self.tg.sent))
        self.assertEqual(len(self.bio_calls()), 3)
        self.assertIsNone(self.engine._rotor_stop)

    def test_a_new_rotation_replaces_the_old_one(self):
        self.engine.ROTATE_SEC = 0.03
        self.owner_types(".ротация старый1 | старый2")
        self.wait_until(lambda: len(self.bio_calls()) >= 1)
        old = self.engine._rotor_stop
        self.owner_types(".ротация новый1 | новый2")
        self.assertTrue(old.is_set())
        self.wait_until(lambda: any(c[2].startswith("новый") for c in self.bio_calls()))
        time.sleep(0.05)
        marker = len(self.bio_calls())
        self.wait_until(lambda: len(self.bio_calls()) >= marker + 3)
        self.assertTrue(all(c[2].startswith("новый") for c in self.bio_calls()[marker:]))

    def test_rotation_reports_when_telegram_refuses_the_bio(self):
        def boom(*a, **k):
            raise RuntimeError("no profile right")

        self.tg.set_business_bio = boom
        self.owner_types(".ротация а | б")
        self.wait_until(lambda: any("Смена био остановилась" in str(s.get("text")) for s in self.tg.sent))
        self.assertEqual(self.tg.sent[-1]["chat_id"], OWNER)

    def test_rotation_stop_with_nothing_running(self):
        self.owner_types(".ротация стоп")
        self.assertIn("не идёт", self.tg.sent[-1]["text"])

    def test_russian_aliases_for_the_old_commands(self):
        self.assertIn(run_dot("монетка", "").animation[-1], ("🪙 Орёл", "🪙 Решка"))
        self.assertRegex(run_dot("кубик", "20").chat_text, r"из 20")
        self.assertEqual(run_dot("кубик", "").dice, "🎲")
        self.assertEqual(run_dot("био", "привет").profile, ("bio", "привет"))
        self.assertEqual(run_dot("имя", "Иван").profile, ("name", "Иван"))
        self.assertIn(".сердца", run_dot("помощь", "").owner_note)


def sent_id(tg, item):
    return tg.sent.index(item) + 1  # FakeTelegram numbers messages by position in `sent`


if __name__ == "__main__":
    unittest.main()
