"""Residents know what each room is for, where they are and what they do, and where every
other resident is and what they do (2026-12-13: "kişiler hangi odada ne yaptığını bilsin").
The data rides in the existing step prompt, no new model call. No real model call."""

import unittest
from unittest import mock

from persona import places
from persona.prompt_template import claude_structure as cs
from tests.test_kasaba_prompt import DATA, Base
from tests.test_persona import make_persona

REG = {**DATA, "arenas": {"Yılmazların evi:banyo": {"bedroom": False, "wc": True},
                          "Yılmazların evi:ana oda": {"bedroom": True, "wc": False}}}
LOCS = {"Has Fırın": {"fırın salonu": ["fırın tezgâhının arkası"]},
        "Yılmazların evi": {"mutfak": ["ocak"], "banyo": ["duş"], "ana oda": ["yatak"]}}
ME, WIFE = "Hasan Yılmaz", "Zeynep Yılmaz"


def resident(name, address, action):
    p = make_persona(name)
    p.scratch.act_address, p.scratch.act_description = address, action
    cs._town[name] = p
    return p


class RoomKnowledgeTest(Base):
    def setUp(self):
        super().setUp()
        self.addCleanup(cs._town.clear)
        places.set_active(places.Registry(REG))
        self.me = resident(ME, "Çınarlı:Has Fırın:fırın salonu:tezgâh", "hamur açıyor")
        resident(WIFE, "Çınarlı:Yılmazların evi:mutfak:ocak",
                 "akşam yemeği için mercimek çorbası pişiriyor ve sofrayı kuruyor")

    def step(self):
        with mock.patch.object(cs, "_get_recent_memories", return_value=""):
            return cs.build_step_prompt(self.me, [], [], LOCS)

    def test_others_room_and_action_are_in_the_prompt(self):
        text = self.step()
        self.assertIn(f"- {WIFE} — Yılmazların evi, mutfak: akşam yemeği için", text)
        line = next(x for x in text.splitlines() if x.startswith(f"- {WIFE} — "))
        action = line.split(": ", 1)[1]
        self.assertLessEqual(len(action), cs.TOWN_ACT_CHARS)

    def test_own_room_and_action_are_said_plainly(self):
        self.assertIn("- Sen — Has Fırın, fırın salonu (ekmek pişirilir, satılır): hamur açıyor",
                      self.step())

    def test_room_uses_are_named(self):
        text = self.step()
        self.assertIn("mutfak: yemek pişirilir, yenir", text)
        self.assertIn("banyo: tuvalet, yıkanılır", text)  # registry wc flag
        self.assertIn("ana oda: uyunur, oturulur", text)  # registry bedroom flag
        self.assertIn("fırın salonu: ekmek pişirilir, satılır", text)

    def test_room_use_of_known_rooms(self):
        self.assertEqual(cs.room_use("Çınarlı Okulu", "sınıf"), "ders yapılır")
        self.assertEqual(cs.room_use("Öz Nalbur", "nalbur dükkânı"), "alışveriş yapılır")
        self.assertEqual(cs.room_use("Gül Lokanta", "lokanta salonu"), "yemek yenir")
        self.assertEqual(cs.room_use("Hiçbir Yer", "depo"), "")

    def test_walking_resident_is_on_the_way(self):
        cs._town[WIFE].scratch.on_site = False
        self.assertIn(f"- {WIFE} — Yılmazların evi, mutfak yolunda:", self.step())

    def test_local_provider_gets_it_too(self):
        with mock.patch.object(cs, "_is_local", return_value=True):
            text = self.step()
        self.assertIn(f"- {WIFE} — Yılmazların evi, mutfak:", text)
        self.assertIn("- Sen — Has Fırın, fırın salonu", text)
        self.assertIn("mutfak: yemek pişirilir, yenir", text)

    def test_no_town_registry_no_section(self):
        places.set_active(None)
        text = self.step()
        self.assertNotIn(f"- {WIFE} — ", text)
        self.assertNotIn("- Sen — ", text)

    def test_new_set_forgets_last_sets_residents(self):
        import reverie

        reverie._reset_modules()
        self.assertEqual(cs._town, {})


class DeepSeekBudgetTest(unittest.TestCase):
    def test_priced_remote_calls_hit_the_limit(self):
        with mock.patch.object(cs, "BUDGET_USD", 20.0), mock.patch.object(cs, "_spent_usd", 0.0), \
                mock.patch.dict(cs._remote_cost, {"cost_usd": 19.99}, clear=True):
            self.assertFalse(cs.over_budget())
            cs._remote_cost["cost_usd"] = 20.0
            self.assertTrue(cs.over_budget())
            self.assertTrue(cs._budget_out("Hasan Yılmaz"))
