from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from autoreply.business import (
    aggro_out_of_context,
    finalize_style,
    is_leak_reply,
    strip_aggro,
    strip_nu_opener,
    thin_filler_mat,
)
from autoreply.critic import polish_draft
from autoreply.fewshot import FewShot
from autoreply.style import history_style_card


class FinalizeStyleTests(unittest.TestCase):
    def test_word_echo_is_regenerated(self):
        from autoreply.business import word_echo

        self.assertTrue(word_echo("Дома", "В смысле, ну дома"))
        self.assertTrue(word_echo("Нейронка?", "Зацени че мне нейронка сделала"))
        self.assertTrue(word_echo("Гпт", "Ну я через гпт сделал"))
        self.assertFalse(word_echo("норм", "как дела норм?"))
        self.assertFalse(word_echo("красиво вышло", "Зацени че мне нейронка сделала"))
        out = finalize_style("Гпт", "Ну я через гпт сделал", regen=lambda hint: "годно вышло, скинь промпт")
        self.assertEqual(out, "годно вышло, скинь промпт")

    def test_own_recent_reply_is_regenerated(self):
        out = finalize_style(
            "Норм, всё как обычно", "Чисто турбо воин)", regen=lambda hint: "ага, турбо навсегда",
            recent=["В доту катаю", "Норм, всё как обычно"],
        )
        self.assertEqual(out, "ага, турбо навсегда")

    def test_single_trailing_dot_dropped_ellipsis_kept(self):
        self.assertEqual(finalize_style("Здарова, бро.", "привет"), "Здарова, бро")
        self.assertEqual(finalize_style("ну хз...", "что думаешь"), "ну хз...")

    def test_aggro_without_provocation_is_flagged(self):
        self.assertTrue(aggro_out_of_context("иди нахуй", "привет, как дела?"))

    def test_aggro_allowed_when_he_started_it(self):
        self.assertFalse(aggro_out_of_context("иди нахуй", "ты вообще охуел, мудак"))
        self.assertFalse(aggro_out_of_context("иди нахуй", "привет", register="dry"))

    def test_strip_aggro_keeps_the_rest(self):
        self.assertEqual(strip_aggro("норм. иди нахуй. ща гляну"), "норм. ща гляну")

    def test_nu_opener_mostly_removed_and_stable(self):
        a = strip_nu_opener("ну ща приду")
        self.assertEqual(a, strip_nu_opener("ну ща приду"))
        removed = [t for t in ("ну ща приду", "ну давай завтра", "ну это пиздец", "ну я щас занят", "ну потом скажу")
                   if not strip_nu_opener(t).lower().startswith("ну")]
        self.assertGreaterEqual(len(removed), 3)

    def test_nu_alone_is_kept(self):
        self.assertEqual(strip_nu_opener("ну"), "ну")

    def test_swearing_is_not_removed_for_girl_or_close(self):
        for register in ("soft", "close"):
            out = polish_draft("бля пиздец, держись", gender="female", register=register)
            self.assertIn("пиздец", out.lower())
            self.assertNotIn("бро", polish_draft("бро бля норм", gender="female", register=register).lower())

    def test_swearing_still_removed_for_family(self):
        self.assertNotIn("пиздец", polish_draft("пиздец ща приеду", register="family").lower())

    def test_finalize_cleans_leading_comma(self):
        self.assertEqual(finalize_style(", ща гляну", "че как", "street"), "ща гляну")

    def test_finalize_regenerates_aggro(self):
        calls = []

        def regen(hint):
            calls.append(hint)
            return "норм, сам как"

        out = finalize_style("иди нахуй", "как дела", "street", regen=regen)
        self.assertEqual(len(calls), 1)
        self.assertEqual(out, "норм, сам как")

    def test_finalize_regenerates_empty_once(self):
        calls = []

        def regen(hint):
            calls.append(hint)
            return "пиздец, держись"

        out = finalize_style("", "заболел", "soft", regen=regen)
        self.assertEqual(len(calls), 1)
        self.assertIn("держись", out)

    def test_finalize_without_regen_never_raises(self):
        self.assertEqual(finalize_style("", "привет", "street"), "")

    def test_glanu_off_topic_is_regenerated(self):
        self.assertEqual(finalize_style("Щас гляну", "Я тоже качаю новый аккаунт", regen=lambda h: "бывает"), "бывает")
        self.assertEqual(finalize_style("Щас гляну", "го в дотку", regen=lambda h: "бывает"), "Щас гляну")

    def test_filler_blya_thinned_but_never_swear_replies(self):
        samples = ["Бля, ща гляну", "Да бля нормально", "ща гляну, бля", "норм бля как", "бля, ну ты даёшь", "бля ладно"]
        cut = [t for t in samples if thin_filler_mat(t, "привет") != t]
        self.assertTrue(0 < len(cut) < len(samples))
        for t in samples:
            self.assertEqual(thin_filler_mat(t, "ты пиздец"), t)
        self.assertEqual(thin_filler_mat("бля", "привет"), "бля")
        self.assertEqual(thin_filler_mat("Пиздец, держись", "привет"), "Пиздец, держись")

    def test_fewshot_header_is_a_leak(self):
        self.assertTrue(is_leak_reply("образцы твоей манеры: Привет"))


class FewShotTests(unittest.TestCase):
    def _write(self, rows):
        d = Path(tempfile.mkdtemp())
        (d / "twin_examples.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
        return d

    def test_missing_file_gives_empty_block(self):
        fs = FewShot(Path(tempfile.mkdtemp()))
        self.assertEqual(fs.block("привет", contact="x"), "")
        self.assertEqual(len(fs), 0)

    def test_picks_similar_and_skips_real_answer_and_names(self):
        d = self._write([
            {"context": ["во сколько завтра встреча"], "reply": ["в 6 как обычно"], "contact_key": "вася"},
            {"context": ["во сколько завтра встреча"], "reply": ["вася в 7"], "contact_key": "вася"},
            {"context": ["как дела"], "reply": ["норм"], "contact_key": "маша"},
            {"context": ["привет"], "reply": ["Привет машка"], "contact_key": "маша"},
        ])
        fs = FewShot(d)
        self.assertEqual(len(fs), 2)
        hits = fs.search("во сколько завтра встреча", contact="маша", k=3)
        self.assertIn("в 6 как обычно", [r for _c, r in hits])
        self.assertEqual(fs.search("во сколько завтра встреча", k=3, exclude_replies={"в 6 как обычно"}), [])

    def test_block_has_header_and_lines(self):
        d = self._write([{"context": ["че делаешь"], "reply": ["лежу"], "contact_key": "x"}])
        block = FewShot(d).block("че делаешь вечером", contact="y")
        self.assertIn("лежу", block)
        self.assertIn("как ты реально отвечал", block.splitlines()[0])


class HistoryCardTests(unittest.TestCase):
    def test_card_without_profile_is_empty(self):
        self.assertEqual(history_style_card(Path(tempfile.mkdtemp())), "")

    def test_card_keeps_mat_in_his_speech(self):
        d = Path(tempfile.mkdtemp())
        (d / "twin_global_profile.json").write_text(
            json.dumps({"median_len": 14, "top_slang": ["бля", "че", "ну"], "lowercase_start_rate": 0.2,
                        "no_end_punct_rate": 0.88, "emoji_rate": 0.03}),
            encoding="utf-8",
        )
        card = history_style_card(d)
        self.assertIn("Мат", card)
        self.assertNotIn("ну,", card.split("Его слова:")[1].split(".")[0])


if __name__ == "__main__":
    unittest.main()
