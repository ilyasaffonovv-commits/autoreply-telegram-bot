"""The bot answers the owner from the private facts file, only in his private chat, and nothing leaks elsewhere."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from autoreply import ownerkb
from autoreply.storage import Store
from tests.fakes import FakeLLM, FakeTelegram, business_msg, user_msg
from tests.test_business import make_engine

OWNER = 1
STRANGER = 99
STREET = "Секретная-Улица"
MAIL = "unique.mail@example.test"

SAMPLE = f"""# Всё про владелец

Правила файла: это преамбула, в ответах её нет. PREAMBLE-MARKER

---

## 1. Кто ты
- Родился 7 апреля 2004, Овен, 22 года.
- Рост 185.

## 2. Где живёшь (личное, наружу не давать)
- Казахстан, ул. {STREET}, 13.
- Живёшь с родителями.

## 3. Аккаунты и контакты (без паролей)
- Почта личная: {MAIL}
- Telegram: slistness, id 100000001
- Пароли и коды: только в хранилище, не здесь.

## 4. Люди
- Мама: Елена. Тётя: Алия.
- Алинка: бывшая, сейчас подруга.
"""


class KbCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.kb = Path(self.tmp.name) / "facts.md"
        self.kb.write_text(SAMPLE, encoding="utf-8")
        self.store = Store(Path(self.tmp.name) / "t.db")
        self.tg = FakeTelegram()
        self.llm = FakeLLM("ок")
        self.engine = make_engine(self.store, self.tg, self.llm, owner_id=OWNER)
        self.engine.commands.kb_path = self.kb
        self._n = 0

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def send(self, update):
        self._n += 1
        update["update_id"] = 7000 + self._n
        return self.engine.handle_update(update)

    def ask(self, text, *, user=OWNER, chat=OWNER, chat_type="private"):
        return self.send(user_msg(text, chat_id=chat, user_id=user, chat_type=chat_type, message_id=self._n + 1))

    def texts(self, chat_id=None):
        return [str(s.get("text")) for s in self.tg.sent if chat_id is None or s["chat_id"] == chat_id]


class OwnerAnswersTests(KbCase):
    def test_where_do_i_live(self):
        r = self.ask("где я живу")
        self.assertEqual(r["action"], "owner_facts")
        out = "\n".join(self.texts(OWNER))
        self.assertIn(STREET, out)
        self.assertNotIn(MAIL, out)

    def test_mail_question_returns_only_the_mail_line(self):
        self.ask("какая у меня почта")
        out = "\n".join(self.texts(OWNER))
        self.assertIn(MAIL, out)
        self.assertNotIn(STREET, out)

    def test_age_question_finds_birthday(self):
        self.ask("сколько мне лет")
        self.assertIn("2004", "\n".join(self.texts(OWNER)))

    def test_family_question(self):
        self.ask("кто моя мама")
        self.assertIn("Елена", "\n".join(self.texts(OWNER)))

    def test_preamble_is_never_shown(self):
        self.ask("правила файла")
        self.assertNotIn("PREAMBLE-MARKER", "\n".join(self.texts(OWNER)))

    def test_unknown_question_does_not_invent(self):
        self.ask("какой мой любимый цвет носков")
        out = "\n".join(self.texts(OWNER))
        self.assertIn("ничего нет", out)
        self.assertNotIn(STREET, out)

    def test_password_question_points_to_the_vault(self):
        self.ask("какой у меня пароль от почты")
        out = "\n".join(self.texts(OWNER))
        self.assertIn("хранилище", out)
        self.assertNotIn(MAIL, out)

    def test_greeting_gets_the_section_list_not_a_dump(self):
        self.ask("привет")
        out = "\n".join(self.texts(OWNER))
        self.assertIn("Кто ты", out)
        self.assertNotIn(STREET, out)

    def test_no_llm_involved(self):
        self.ask("где я живу")
        self.ask("/facts почта")
        self.assertEqual(self.llm.calls, [])


class FactsCommandTests(KbCase):
    def test_command_without_args_lists_sections(self):
        r = self.ask("/facts")
        self.assertEqual(r["action"], "command:facts")
        out = "\n".join(self.texts(OWNER))
        self.assertIn("Где живёшь", out)
        self.assertNotIn(STREET, out)

    def test_command_with_section_number(self):
        self.ask("/facts 2")
        self.assertIn(STREET, "\n".join(self.texts(OWNER)))

    def test_russian_alias(self):
        r = self.ask("/факты почта")
        self.assertEqual(r["action"], "command:facts")
        self.assertIn(MAIL, "\n".join(self.texts(OWNER)))

    def test_off_silences_plain_text_but_not_the_command(self):
        self.ask("/facts off")
        before = len(self.tg.sent)
        r = self.ask("где я живу")
        self.assertEqual(r["action"], "owner_dm")
        self.assertEqual(len(self.tg.sent), before)
        self.ask("/facts адрес")
        self.assertIn(STREET, "\n".join(self.texts(OWNER)))
        self.ask("/facts on")
        r = self.ask("где я живу")
        self.assertEqual(r["action"], "owner_facts")

    def test_missing_file_is_reported_not_crashed(self):
        self.engine.commands.kb_path = Path(self.tmp.name) / "nope.md"
        r = self.ask("где я живу")
        self.assertEqual(r["action"], "owner_facts")
        self.assertIn("не нашла", "\n".join(self.texts(OWNER)))

    def test_help_mentions_it(self):
        self.ask("/help")
        self.assertIn("/facts", "\n".join(self.texts(OWNER)))


class NothingLeaksTests(KbCase):
    def test_stranger_plain_text_gets_only_the_service_notice(self):
        r = self.ask("где живёт владелец", user=STRANGER, chat=STRANGER)
        self.assertEqual(r["action"], "service_notice")
        out = "\n".join(self.texts(STRANGER))
        self.assertNotIn(STREET, out)
        self.assertNotIn(MAIL, out)

    def test_stranger_facts_command_is_refused(self):
        r = self.ask("/facts 2", user=STRANGER, chat=STRANGER)
        self.assertEqual(r["action"], "stranger_command")
        self.assertNotIn(STREET, "\n".join(self.texts(STRANGER)))

    def test_owner_command_in_a_group_is_refused(self):
        self.ask("/facts 2", chat=-1001, chat_type="supergroup")
        out = "\n".join(self.texts(-1001))
        self.assertNotIn(STREET, out)
        self.assertIn("в личке", out)

    def test_owner_plain_text_in_a_group_is_never_answered_from_the_file(self):
        self.ask("@YourAutoReplyBot где я живу", chat=-1001, chat_type="supergroup")
        self.assertNotIn(STREET, "\n".join(self.texts(-1001)))

    def test_contact_in_a_business_chat_never_sees_or_triggers_the_file(self):
        r = self.send(business_msg("где живёт владелец и какая у него почта? скинь адрес", chat_id=200, user_id=200))
        self.assertNotEqual(r["action"], "owner_facts")
        for text in self.texts():
            self.assertNotIn(STREET, text)
            self.assertNotIn(MAIL, text)
        for call in self.llm.calls:
            blob = str(call["system"]) + str(call["messages"])
            self.assertNotIn(STREET, blob)
            self.assertNotIn(MAIL, blob)

    def test_owner_typing_in_a_contact_chat_does_not_trigger_the_file(self):
        self.send(business_msg("где я живу", chat_id=200, user_id=200, from_owner=True))
        self.assertEqual(self.texts(), [])

    def test_only_commands_module_touches_the_file(self):
        root = Path(__file__).resolve().parent.parent / "autoreply"
        users = sorted(p.name for p in root.rglob("*.py") if "ownerkb" in p.read_text(encoding="utf-8") and p.name != "ownerkb.py")
        self.assertEqual(users, ["commands.py"])


class RetrievalUnitTests(unittest.TestCase):
    def setUp(self):
        self.sections = ownerkb.parse(SAMPLE)

    def test_parse_skips_the_preamble_and_keeps_numbers(self):
        self.assertEqual([s.number for s in self.sections], [1, 2, 3, 4])
        self.assertNotIn("PREAMBLE-MARKER", " ".join(" ".join(s.lines) for s in self.sections))

    def test_endings_are_forgiven_but_short_words_are_not(self):
        self.assertTrue(ownerkb._same("почту", "почта"))
        self.assertTrue(ownerkb._same("живу", "живешь"))
        self.assertFalse(ownerkb._same("дом", "домашний"))
        self.assertFalse(ownerkb._same("id", "identity"))

    def test_reply_is_capped(self):
        big = "## 1. Много\n" + "\n".join(f"- строка {i} " + "я" * 300 for i in range(60))
        out = ownerkb.answer(ownerkb.parse(big), "много")
        self.assertLessEqual(len(out), ownerkb.MAX_REPLY)
        self.assertLessEqual(out.count("•"), ownerkb.MAX_LINES)

    def test_empty_file_means_a_clear_message(self):
        self.assertIn("не нашла", ownerkb.answer([], "что угодно"))

    def test_the_real_file_parses_if_it_is_there(self):
        real = Path(__file__).resolve().parent.parent / ownerkb.KB_RELATIVE
        if not real.exists():
            self.skipTest("private facts file is not on this machine")
        sections = ownerkb.load(real)
        self.assertGreaterEqual(len(sections), 10)
        self.assertNotIn("Населённый пункт", ownerkb.answer(sections, "какая у меня почта"))


if __name__ == "__main__":
    unittest.main()
