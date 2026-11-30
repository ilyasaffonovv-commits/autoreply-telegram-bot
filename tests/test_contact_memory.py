from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from autoreply.import_tg import import_html_export
from autoreply.memory import pick_snippets
from autoreply.storage import Store

from tests.fakes import FakeLLM, FakeTelegram, business_msg
from tests.test_business import make_engine


HTML = """
<html><body>
<div class="message"><div class="from_name">владелец</div><div class="text">ну здарова</div></div>
<div class="message"><div class="from_name">Алинка</div><div class="text">можешь погадать мне</div></div>
<div class="message"><div class="from_name">владелец</div><div class="text">ща гляну кис</div></div>
<div class="message"><div class="from_name">Алинка</div><div class="text">мы с тобой в субботу</div></div>
</body></html>
"""


class ContactMemoryTests(unittest.TestCase):
    def test_import_and_match_alina(self):
        db = Path(tempfile.mkdtemp()) / "m.db"
        store = Store(db)
        html = Path(tempfile.mkdtemp()) / "messages.html"
        html.write_text(HTML, encoding="utf-8")
        stats = import_html_export(store, [html], ["владелец", "Owner"])
        self.assertGreaterEqual(stats.get("contacts") or 0, 1)
        mem = store.find_contact_memory("Алина")
        self.assertTrue(mem)
        self.assertIn("погадать", (mem.get("summary") or "") + (mem.get("snippets") or ""))
        prompt = store.memory_prompt(mem)
        self.assertIn("они:", prompt)

    def test_voice_cap_does_not_stop_contacts(self):
        db = Path(tempfile.mkdtemp()) / "c.db"
        store = Store(db)
        tmp = Path(tempfile.mkdtemp())
        files = []
        for i, who in enumerate(["Алина", "Катя", "Вася", "Олег"]):
            p = tmp / f"chat_{i}" / "messages.html"
            p.parent.mkdir()
            p.write_text(
                "<html><body>"
                f'<div class="message"><div class="from_name">владелец</div><div class="text">ну здарова {i} бро че как там дела</div></div>'
                f'<div class="message"><div class="from_name">{who}</div><div class="text">привет это {who}</div></div>'
                "</body></html>",
                encoding="utf-8",
            )
            files.append(p)
        stats = import_html_export(store, files, ["владелец"], max_voice=2)
        self.assertEqual(stats["contacts"], 4)
        self.assertLessEqual(stats["added"], 2)
        self.assertTrue(store.find_contact_memory("Олег"))

    def test_snippets_keep_old_drop_junk_tail(self):
        owners = {"owner"}
        rows = [("владелец", "ну здарова"), ("Маша", "мы с тобой в субботу")]
        rows += [("владелец", "память дырявая если честно")] * 25
        blob = "\n".join(pick_snippets(rows, owners))
        self.assertIn("субботу", blob)
        self.assertNotIn("дырявая", blob)


from autoreply.business import guess_register, style_for_register


class RegisterTests(unittest.TestCase):
    def test_nsfw_girl_is_close_not_church(self):
        self.assertEqual(guess_register("female", "а сиськи хочешь скину?"), "close")
        card = style_for_register("", "close").lower()
        self.assertTrue("интим" in card or "флирт" in card)
        mixed = style_for_register("Примеры его реплик:\n- ну здарова", "close")
        self.assertIn("ну здарова", mixed)
        self.assertIn("ДЕВУШКА", mixed)

    def test_dad_is_dry(self):
        self.assertEqual(guess_register("male", "Как дела?", name="батя"), "family")
        self.assertEqual(guess_register("male", "Привет сынок"), "family")
        self.assertIn("отец", style_for_register("", "family").lower())
        from autoreply.critic import polish_draft, critic_issues
        self.assertNotIn("бля", polish_draft("бля норм", register="family"))
        self.assertIn("swear", critic_issues("бля норм", register="family"))
        self.assertIn("бля", polish_draft("бля тебе пиздец", register="dry"))

    def test_prude_line_is_junk(self):
        from autoreply.memory import is_junk_line
        self.assertTrue(is_junk_line("неа) давай без этого"))
        self.assertFalse(is_junk_line("ну кидай"))

    def test_persona_gets_old_chat(self):
        db = Path(tempfile.mkdtemp()) / "p.db"
        store = Store(db)
        store.upsert_contact_memory(
            "маша",
            "Маша",
            ["я: ну здарова", "они: мы с тобой в субботу"],
        )
        tg, llm = FakeTelegram(), FakeLLM("ок помню субботу")
        eng = make_engine(store, tg, llm)
        eng.handle_update(
            business_msg("че как", chat_id=9, user_id=9, message_id=1, first_name="Маша")
        )
        system = llm.calls[-1]["system"]
        self.assertIn("субботу", system)


if __name__ == "__main__":
    unittest.main()
