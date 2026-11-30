from __future__ import annotations

import unittest

from autoreply.policy import (
    chat_kind,
    extract_text,
    is_from_bot,
    is_mention_or_reply,
    is_service_message,
    parse_command,
    should_autoreply,
    smart_should_reply,
)
from tests.fakes import user_msg


BOT = "YourAutoReplyBot"
BOT_ID = 100000001
NAMES = ["owner", "autoreply"]


class ChatKindTests(unittest.TestCase):
    def test_ru_command_alias(self):
        self.assertEqual(parse_command("/импорт", BOT), ("import", ""))
        self.assertEqual(parse_command("/статус", BOT), ("status", ""))
        self.assertEqual(parse_command("/кто gf", BOT), ("who", "gf"))
        self.assertEqual(parse_command("/help", BOT), ("help", ""))

    def test_poll_is_not_service_anymore(self):
        self.assertFalse(is_service_message({"poll": {"question": "a"}}))
        self.assertTrue(is_service_message({"dice": {"emoji": "🎲"}}))
        self.assertFalse(is_service_message({"text": "че как"}))
        self.assertFalse(is_service_message({"venue": {"title": "x"}}))
        self.assertFalse(is_service_message({"contact": {"phone_number": "1"}}))

    def test_zero_width_stripped(self):
        self.assertEqual(extract_text({"text": "при\u200bвет"}), "привет")

    def test_private(self):
        self.assertEqual(chat_kind({"type": "private"}), "private")

    def test_group(self):
        self.assertEqual(chat_kind({"type": "group"}), "group")
        self.assertEqual(chat_kind({"type": "supergroup"}), "group")

    def test_channel(self):
        self.assertEqual(chat_kind({"type": "channel"}), "channel")


class TriggerTests(unittest.TestCase):
    def test_mention_entity(self):
        msg = user_msg(
            "@YourAutoReplyBot привет",
            chat_type="supergroup",
            entities=[{"type": "mention", "offset": 0, "length": 18}],
        )["message"]
        self.assertTrue(is_mention_or_reply(msg, BOT, BOT_ID))

    def test_reply_to_bot(self):
        msg = user_msg("ок", chat_type="supergroup", reply_to_bot=True)["message"]
        self.assertTrue(is_mention_or_reply(msg, BOT, BOT_ID))

    def test_plain_text_not_mention(self):
        msg = user_msg("просто болтаем", chat_type="supergroup")["message"]
        self.assertFalse(is_mention_or_reply(msg, BOT, BOT_ID))

    def test_command_for_other_bot_ignored(self):
        self.assertIsNone(parse_command("/start@OtherBot", BOT))

    def test_command_targeted(self):
        self.assertEqual(parse_command("/mode@YourAutoReplyBot smart", BOT), ("mode", "smart"))

    def test_command_plain(self):
        self.assertEqual(parse_command("/help", BOT), ("help", ""))


class ModeTests(unittest.TestCase):
    def test_private_always(self):
        msg = user_msg("hi")["message"]
        self.assertTrue(should_autoreply("private", "off", msg, BOT, BOT_ID, NAMES))

    def test_group_off(self):
        msg = user_msg("@YourAutoReplyBot hi", chat_type="supergroup")["message"]
        self.assertFalse(should_autoreply("group", "off", msg, BOT, BOT_ID, NAMES))

    def test_group_always(self):
        msg = user_msg("hi", chat_type="supergroup")["message"]
        self.assertTrue(should_autoreply("group", "always", msg, BOT, BOT_ID, NAMES))

    def test_group_mention_requires_trigger(self):
        plain = user_msg("hi", chat_type="supergroup")["message"]
        mentioned = user_msg(
            "@YourAutoReplyBot hi",
            chat_type="supergroup",
            entities=[{"type": "mention", "offset": 0, "length": 18}],
        )["message"]
        self.assertFalse(should_autoreply("group", "mention", plain, BOT, BOT_ID, NAMES))
        self.assertTrue(should_autoreply("group", "mention", mentioned, BOT, BOT_ID, NAMES))

    def test_ignores_other_bots(self):
        msg = user_msg("hi", chat_type="supergroup", is_bot=True)["message"]
        self.assertTrue(is_from_bot(msg))
        self.assertFalse(should_autoreply("group", "always", msg, BOT, BOT_ID, NAMES))

    def test_channel_never(self):
        msg = user_msg("hi", chat_type="channel")["message"]
        self.assertFalse(should_autoreply("channel", "always", msg, BOT, BOT_ID, NAMES))


class SmartTests(unittest.TestCase):
    def test_question(self):
        msg = user_msg("Как дела?", chat_type="supergroup")["message"]
        self.assertTrue(smart_should_reply(msg, BOT, BOT_ID, NAMES))

    def test_name(self):
        msg = user_msg("owner, поясни", chat_type="supergroup")["message"]
        self.assertTrue(smart_should_reply(msg, BOT, BOT_ID, NAMES))

    def test_followup_window(self):
        msg = user_msg("а дальше?", chat_type="supergroup")["message"]
        self.assertTrue(smart_should_reply(msg, BOT, BOT_ID, NAMES, last_bot_ts=100, now=120))

    def test_idle_chatter(self):
        msg = user_msg("сегодня отличная погода кстати", chat_type="supergroup")["message"]
        self.assertFalse(smart_should_reply(msg, BOT, BOT_ID, NAMES, last_bot_ts=1, now=10000))

    def test_help_word(self):
        msg = user_msg("help me with python", chat_type="supergroup")["message"]
        self.assertTrue(smart_should_reply(msg, BOT, BOT_ID, NAMES))


if __name__ == "__main__":
    unittest.main()
