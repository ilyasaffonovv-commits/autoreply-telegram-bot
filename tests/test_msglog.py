"""Cards for messages the other person edited or deleted in the owner's Business chats."""
from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from autoreply.msglog import MAX_CARD_ITEMS, delete_card, edit_card, message_media
from autoreply.storage import Store
from tests.fakes import FakeLLM, FakeTelegram, business_msg, user_msg
from tests.test_business import make_engine

OWNER = 1
SECRET = "секретный-текст-123"
_seq = [0]


def edited(text, message_id, **kw):
    msg = business_msg(text, message_id=message_id, **kw)["business_message"]
    msg["edit_date"] = 2
    _seq[0] += 1
    return {"update_id": 700000 + _seq[0], "edited_business_message": msg}


def deleted(ids, chat_id=200, conn_id="bc-1"):
    _seq[0] += 1
    return {
        "update_id": 800000 + _seq[0],
        "deleted_business_messages": {
            "business_connection_id": conn_id,
            "chat": {"id": chat_id, "type": "private", "first_name": "Alex"},
            "message_ids": list(ids),
        },
    }


class MsgLogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "t.db")
        self.tg = FakeTelegram()
        self.engine = make_engine(self.store, self.tg, FakeLLM("ок"), owner_id=OWNER, dry_run=True)
        self.engine.set_global_auto(False)  # we only care about the log here, not about replies

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def cards(self):
        return [s["text"] for s in self.tg.sent if s["chat_id"] == OWNER and str(s.get("text", "")).startswith(("✏️", "🗑"))]

    def incoming(self, text, mid, **kw):
        return self.engine.handle_update(business_msg(text, message_id=mid, **kw))

    def test_edit_shows_old_and_new_text_with_link(self):
        self.incoming("привет, как дела", 10)
        r = self.engine.handle_update(edited("привет, как жизнь", 10))
        self.assertEqual(r["action"], "skip_edited")
        (card,) = self.cards()
        self.assertIn("✏️ Изменено сообщение пользователя Alex (@contact)", card)
        self.assertIn("Старый текст:\nпривет, как дела", card)
        self.assertIn("Новый текст:\nпривет, как жизнь", card)
        self.assertIn("Перейти в чат: https://t.me/contact", card)

    def test_second_edit_compares_with_the_previous_edit(self):
        self.incoming("раз", 11)
        self.engine.handle_update(edited("два", 11))
        self.engine.handle_update(edited("три", 11))
        self.assertIn("Старый текст:\nдва", self.cards()[-1])
        self.assertIn("Новый текст:\nтри", self.cards()[-1])

    def test_edit_of_unseen_message_says_old_text_is_unknown(self):
        self.engine.handle_update(edited("новое", 12))
        (card,) = self.cards()
        self.assertIn("не сохранён", card)
        self.assertIn("Новый текст:\nновое", card)

    def test_unchanged_text_makes_no_card(self):
        self.incoming("то же самое", 13)
        self.engine.handle_update(edited("то же самое", 13))
        self.assertEqual(self.cards(), [])

    def test_delete_shows_the_text_and_forgets_it(self):
        self.incoming("удали меня", 20)
        r = self.engine.handle_update(deleted([20]))
        self.assertEqual(r["action"], "deleted_business")
        (card,) = self.cards()
        self.assertIn("🗑 Удалено сообщение пользователя Alex (@contact)", card)
        self.assertIn("удали меня", card)
        self.assertIsNone(self.store.get_biz_message(200, 20))

    def test_bulk_delete_is_one_card_with_overflow_line(self):
        total = MAX_CARD_ITEMS + 3
        for i in range(total):
            self.incoming(f"сообщение {i}", 100 + i)
        self.engine.handle_update(deleted([100 + i for i in range(total)]))
        (card,) = self.cards()
        self.assertIn(f"Удалено сообщений пользователя Alex (@contact): {total}", card)
        self.assertIn("…и ещё 3", card)
        self.assertIn("сообщение 0", card)
        self.assertNotIn(f"сообщение {total - 1}", card)

    def test_deleting_unknown_ids_makes_no_card(self):
        self.engine.handle_update(deleted([999, 1000]))
        self.assertEqual(self.cards(), [])

    def test_deleted_photo_is_sent_back_to_the_owner(self):
        self.incoming("смотри", 30, photo=True)
        self.engine.handle_update(deleted([30]))
        (card,) = self.cards()
        self.assertIn("[фото] смотри", card)
        self.assertIn({"chat_id": OWNER, "resent": "photo", "file_id": "ph-big"}, self.tg.sent)

    def test_owner_and_bot_messages_are_not_remembered(self):
        self.incoming("это пишу я", 40, from_owner=True)
        self.incoming("это пишет бот за меня", 41, echo=True)
        self.assertEqual(self.store.count_biz_cache(), 0)
        self.engine.handle_update(deleted([40, 41]))
        self.assertEqual(self.cards(), [])

    def test_foreign_connection_gets_no_cards_and_touches_nothing(self):
        self.incoming("настоящее", 50)
        self.tg.connections["evil"] = {
            "id": "evil", "user": {"id": 99}, "user_chat_id": 99, "is_enabled": True, "can_reply": True,
        }
        r1 = self.engine.handle_update(edited("подделка", 50, conn_id="evil"))
        r2 = self.engine.handle_update(deleted([50], conn_id="evil"))
        self.assertEqual((r1["action"], r2["action"]), ("unknown_connection", "unknown_connection"))
        self.assertEqual(self.cards(), [])
        self.assertEqual(self.store.get_biz_message(200, 50)["text"], "настоящее")

    def test_log_off_stops_remembering_and_cards(self):
        self.engine.handle_update(user_msg("/log off", chat_id=OWNER, user_id=OWNER, message_id=900))
        self.assertIn("OFF", self.tg.sent[-1]["text"])
        self.incoming("не запоминай", 60)
        self.assertEqual(self.store.count_biz_cache(), 0)
        self.engine.handle_update(edited("правка", 60))
        self.engine.handle_update(deleted([60]))
        self.assertEqual(self.cards(), [])

    def test_log_clear_and_status(self):
        self.incoming("раз", 70)
        self.incoming("два", 71)
        self.engine.handle_update(user_msg("/log", chat_id=OWNER, user_id=OWNER, message_id=901))
        self.assertIn("В памяти 2", self.tg.sent[-1]["text"])
        self.engine.handle_update(user_msg("/log clear", chat_id=OWNER, user_id=OWNER, message_id=902))
        self.assertIn("2", self.tg.sent[-1]["text"])
        self.assertEqual(self.store.count_biz_cache(), 0)

    def test_stranger_cannot_use_log_command(self):
        self.incoming("храни", 80)
        before = len(self.tg.sent)
        self.engine.handle_update(user_msg("/log clear", chat_id=777, user_id=777, message_id=903))
        self.assertEqual(self.store.count_biz_cache(), 1)
        self.assertNotIn("Журнал", " ".join(str(s.get("text")) for s in self.tg.sent[before:]))

    def test_old_cache_rows_are_pruned(self):
        self.incoming("старое", 90)
        self.incoming("свежее", 91)
        self.store.conn.execute(
            "UPDATE biz_cache SET created_at=? WHERE message_id=90", (time.time() - 15 * 86400,)
        )
        self.store.prune_housekeeping()
        self.assertIsNone(self.store.get_biz_message(200, 90))
        self.assertIsNotNone(self.store.get_biz_message(200, 91))

    def test_log_feature_never_writes_message_text_to_the_event_log(self):
        # (the engine's older skip-path logs a short preview of incoming text; the new journal adds nothing)
        self.incoming(SECRET, 95)
        self.engine.handle_update(edited(SECRET + " v2", 95))
        self.engine.handle_update(deleted([95]))
        events = self.store.recent_events(500)
        self.assertNotIn("v2", " ".join(str(e.get("message")) for e in events))
        self.assertNotIn(SECRET, " ".join(str(e.get("message")) for e in events if e.get("kind") == "msglog"))

    def test_card_survives_a_failing_telegram_send(self):
        self.incoming("привет", 96)
        self.tg.raise_on_send = True
        r = self.engine.handle_update(edited("пока", 96))  # notify_owner swallows the send error
        self.assertEqual(r["action"], "skip_edited")


class MsgLogUnitTests(unittest.TestCase):
    def test_message_media_picks_best_photo_and_other_kinds(self):
        self.assertEqual(message_media({"photo": [{"file_id": "s"}, {"file_id": "big"}]}), ("photo", "big"))
        self.assertEqual(message_media({"voice": {"file_id": "v"}}), ("voice", "v"))
        self.assertEqual(message_media({"sticker": {"file_id": "st"}}), ("sticker", "st"))
        self.assertEqual(message_media({"text": "hi"}), ("text", ""))

    def test_cards_without_username_use_user_link(self):
        self.assertIn("tg://user?id=5", edit_card("Bob", None, 5, "a", "b"))
        self.assertIn("tg://user?id=5", delete_card("Bob", None, 5, ["a"]))
        self.assertNotIn("@", edit_card("Bob", None, 5, "a", "b").split("\n")[0])


if __name__ == "__main__":
    unittest.main()
