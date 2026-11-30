from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from autoreply.twin import (
    ContactProfile,
    FactBook,
    TwinStore,
    decide,
    plan_messages,
    requires_owner,
    resolve_action,
    ExampleRetriever,
    owner_similarity_score,
    aggregate_similarity,
)
from autoreply.twin.contact_profile import build_profile_from_turns
from autoreply.twin.facts import reply_makes_forbidden_claim
from autoreply.twin.dataset import build_dataset

ROOT = Path(__file__).resolve().parent.parent


class Modes(unittest.TestCase):
    def test_default_off_does_nothing(self):
        self.assertEqual(resolve_action("OFF", global_pause=False), "none")
        self.assertEqual(resolve_action(None, global_pause=False), "none")

    def test_shadow_and_draft_never_send(self):
        self.assertEqual(resolve_action("SHADOW", global_pause=False), "shadow")
        self.assertEqual(resolve_action("DRAFT", global_pause=True), "draft")

    def test_auto_sends_only_without_pause(self):
        self.assertEqual(resolve_action("AUTO", global_pause=False), "send")
        self.assertEqual(resolve_action("AUTO", global_pause=True), "draft")

    def test_smart_non_reply_never_sends(self):
        self.assertEqual(resolve_action("SMART", global_pause=False, decision="WAIT"), "none")
        self.assertEqual(resolve_action("SMART", global_pause=False, decision="OWNER_REQUIRED"), "draft")
        self.assertEqual(resolve_action("SMART", global_pause=False, decision="REPLY"), "send")


class Facts(unittest.TestCase):
    def test_owner_required_topics(self):
        for t in ["скинь 5000 на карту", "подпишем договор завтра", "код из смс скажи", "давай в 18:00 встретимся"]:
            self.assertTrue(requires_owner(t), t)
        for t in ["как дела", "чё делаешь", "го катку"]:
            self.assertFalse(requires_owner(t), t)

    def test_forbidden_self_claims(self):
        self.assertTrue(reply_makes_forbidden_claim("я сейчас в магазине"))
        self.assertTrue(reply_makes_forbidden_claim("щас переведу, договорились"))
        self.assertFalse(reply_makes_forbidden_claim("хз, попозже гляну"))

    def test_factbook_status(self):
        fb = FactBook(known="владелец, Алматы, дота ник TALENTLESS", inferred=["у него завтра съёмка"])
        self.assertEqual(fb.status("алматы"), "KNOWN")
        self.assertEqual(fb.status("съёмка"), "INFERRED")
        self.assertEqual(fb.status("зарплата"), "UNKNOWN")
        self.assertEqual(fb.need_owner_for(["алматы", "зарплата"]), ["зарплата"])


class Profile(unittest.TestCase):
    def test_roundtrip(self):
        p = ContactProfile(contact_key="andrey", title="Андрей", tone="street", profanity=0.4, topics=["дота"])
        again = ContactProfile.from_json(p.to_json())
        self.assertEqual(again.title, "Андрей")
        self.assertEqual(again.topics, ["дота"])
        self.assertAlmostEqual(again.profanity, 0.4)

    def test_build_from_turns_close(self):
        turns = [
            ("Alina", "привет любимый"),
            ("owner", "привет малыш"),
            ("owner", "скучаю"),
            ("Alina", "я тоже целую"),
            ("owner", "целую, скучаю жутко"),
        ]
        p = build_profile_from_turns("alina", "Алина", turns)
        self.assertEqual(p.relationship, "close")
        self.assertEqual(p.tone, "close")
        self.assertGreater(p.sample_count, 0)


class Shape(unittest.TestCase):
    def test_burst_split(self):
        plan = plan_messages("да\nщас буду\nминут 20")
        self.assertEqual(plan.action, "REPLY")
        self.assertEqual(plan.messages, ["да", "щас буду", "минут 20"])
        self.assertEqual(len(plan.delay_pattern), 3)

    def test_non_reply(self):
        plan = plan_messages("", action="WAIT", reason="finished")
        self.assertEqual(plan.action, "WAIT")
        self.assertIn("WAIT", plan.render())


class DecisionEngine(unittest.TestCase):
    def test_owner_required(self):
        self.assertEqual(decide("скинь денег на карту").action, "OWNER_REQUIRED")

    def test_ignore_ack_after_my_message(self):
        self.assertEqual(decide("ок", owner_wrote_last=True).action, "IGNORE")

    def test_reply_to_question(self):
        self.assertEqual(decide("ты дома сегодня?").action, "REPLY")

    def test_wait_on_burst(self):
        self.assertEqual(decide("слушай", incoming_burst_pending=True).action, "WAIT")

    def test_takeover(self):
        self.assertEqual(decide("привет", takeover_active=True).action, "WAIT")


class Retrieval(unittest.TestCase):
    def test_search_prefers_similar_and_same_contact(self):
        r = ExampleRetriever()
        r.add("ты дома?", "да дома", contact_key="andrey")
        r.add("го катку", "ща гляну", contact_key="andrey")
        r.add("как погода", "хз не смотрел", contact_key="misc")
        hits = r.search("ты сегодня дома вечером?", contact_key="andrey", k=2)
        self.assertTrue(hits)
        self.assertEqual(hits[0].reply, "да дома")
        self.assertIn("Похожие реальные", r.style_block("ты дома?", contact_key="andrey"))


class Evaluation(unittest.TestCase):
    def test_identical_is_one(self):
        s = owner_similarity_score("да норм", "да норм")
        self.assertEqual(s["OWNER_SIMILARITY_SCORE"], 1.0)

    def test_ai_ish_vs_real_low(self):
        s = owner_similarity_score(
            "Здравствуйте! Я обязательно помогу вам с этим вопросом.",
            "да хз",
        )
        self.assertLess(s["OWNER_SIMILARITY_SCORE"], 0.5)

    def test_aggregate_none_without_samples(self):
        self.assertIsNone(aggregate_similarity([]))
        agg = aggregate_similarity([owner_similarity_score("да", "да"), owner_similarity_score("нет", "неа")])
        self.assertEqual(agg["n"], 2)


class Store(unittest.TestCase):
    def setUp(self):
        self.db = Path(tempfile.mkdtemp()) / "twin.db"
        self.s = TwinStore(self.db)

    def tearDown(self):
        self.s.close()

    def test_mode_and_pause_persist(self):
        self.s.set_mode("andrey", "SHADOW")
        self.s.set_global_pause(True)
        s2 = TwinStore(self.db)
        self.assertEqual(s2.get_mode("andrey"), "SHADOW")
        self.assertTrue(s2.global_pause())
        s2.close()

    def test_profile_persist(self):
        self.s.save_profile(ContactProfile(contact_key="misha", title="Миша", topics=["дота"]))
        self.assertEqual(self.s.get_profile("misha").topics, ["дота"])

    def test_shadow_flow(self):
        sid = self.s.record_prediction(
            "ты дома?", "да\nскоро буду", contact_key="andrey",
            prediction_msgs=["да", "скоро буду"],
        )
        self.assertIsNotNone(self.s.open_prediction("andrey"))
        scores = self.s.resolve_prediction(sid, "да щас буду", real_msgs=["да щас буду"])
        self.assertIn("OWNER_SIMILARITY_SCORE", scores)
        self.assertIsNone(self.s.open_prediction("andrey"))
        summ = self.s.evaluation_summary()
        self.assertEqual(summ["n"], 1)


class Panel(unittest.TestCase):
    def test_renders(self):
        from autoreply.twin import panel
        db = Path(tempfile.mkdtemp()) / "p.db"
        t = TwinStore(db)
        t.save_profile(ContactProfile(contact_key="andrey", title="Андрей", tone="street"))
        self.assertIn("GLOBAL PAUSE: ON", panel.render(t, "pause", "on"))
        self.assertTrue(t.global_pause())
        self.assertIn("Андрей", panel.render(t, "contacts"))
        self.assertIn("MODE SHADOW", panel.render(t, "mode", "andrey SHADOW"))
        self.assertIn("недостаточно данных", panel.render(t, "quality"))
        self.assertIn("DIGITAL TWIN", panel.render(t, "status"))
        t.close()


class Dataset(unittest.TestCase):
    def test_build_from_project_import_folder(self):
        folder = ROOT / "import"
        if not folder.exists():
            self.skipTest("no import folder")
        res = build_dataset(folder, owner_id=100000001, owner_names=["Owner", "владелец", "august"])
        # HTML exports are present in the repo; expect at least a parse result
        self.assertIn(res.source.split(":")[0], {"html", "json", "none"})
        summ = res.summary()
        self.assertIn("reply_turns", summ)


if __name__ == "__main__":
    unittest.main()
