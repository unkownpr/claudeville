"""Regression tests for the B20 review (inceleme-b20 #1-#10): a capitalised first word
read as a name before "yerken", a seek walk for any name in the caption, "değişiklik
yok" calling a meeting off, the order already asked called "not asked", food brought
from home turned into waiting, a walk dropping the held caption, an evening slot holding
solo compaction until it ended, a nap on the sofa at 21:30 as the night, "25 liraya" no
price and group talk cancelling every hearer's meeting. No real Claude calls."""

from unittest import mock

from persona import money, needs
import persona.persona as pp
from persona.prompt_template import claude_structure as cs
from tests.test_persona import make_persona
from tests.test_yasam_tur2 import talking
from tests.test_yasam_tur9a import CAFE, COUNTER, ISA, KLAUS, MARIA, OWNERS, wallet
from tests.test_yasam_tur14a import at, body, step
from tests.test_yasam_tur14b import MARIA_ROOM, Town, client_for, resident
from tests.test_yasam_tur16a import OwnerRegistry
from tests.test_yasam_tur20a import UNSERVED_SANDWICH, isabella, seated_klaus
from tests.test_yasam_tur20b import DORM, MARIA_DAY, NO_GAME, PARK, SEEK, evening_three

TOWN = {"Isabella", "Maria", "Klaus"}


# --------------------------------------------------------------------------- 1. names

class OnlyResidentsAreNamesTest(OwnerRegistry):
    """#1: "Mutfakta yemeğini yerken ..." read "Mutfakta" as a name: not fed, not billed."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(needs, "RESIDENTS", set(TOWN))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_capitalised_first_word_is_no_name(self):
        for act in ("Mutfakta yemeğini yerken telefonuna bakıyor",
                    "Kütüphanede sandviçini yerken not alıyor",
                    "Bir şeyler yerken kitap okuyor",
                    "Simidini yerken gazeteye göz atıyor"):
            self.assertIn(needs.hunger_kind(act), ("meal", "snack"), act)

    def test_a_resident_before_yerken_is_their_meal(self):
        for act in ("Klaus yemeğini yerken tezgâhın arkasından kafeyi izliyor",
                    "Maria sandviçini yerken tezgahı siliyor"):
            self.assertIsNone(needs.hunger_kind(act), act)

    def test_a_new_persona_is_a_resident(self):
        with mock.patch.object(needs, "RESIDENTS", set()), \
                mock.patch("persona.persona.MemoryTree"), \
                mock.patch("persona.persona.AssociativeMemory"), \
                mock.patch("persona.persona.Scratch"), \
                mock.patch("persona.persona.UnifiedPersonaClient"):
            from persona.persona import Persona
            Persona("Wolfgang Schulz", "/nonexistent")
            self.assertEqual(needs.RESIDENTS, {"Wolfgang"})
            self.assertEqual(needs.hunger_kind("Mutfakta yemeğini yerken düşünüyor"), "meal")
            self.assertIsNone(needs.hunger_kind("Wolfgang yemeğini yerken düşünüyor"))

    def test_the_owner_eating_in_the_kitchen_is_fed(self):
        isa = body(isabella("tezgahın arkasında bardak siliyor", at(13, 0)), hunger=60.0)
        step(isa, "Mutfakta yemeğini yerken telefonuna bakıyor")
        step(isa, "Mutfakta yemeğini yerken telefonuna bakıyor")
        self.assertLess(isa.needs["hunger"], 60.0)


# --------------------------------------------------------------------------- 2. seek

class GenericSeekNeedsACaseTest(Town):
    """#2: run 15, Maria 19:12 "Klaus gelmeyince odasına dönüp..." walked to Klaus's room."""

    def maria_and_klaus(self):
        maria = resident(MARIA, DORM, at(19, 12), tile=(14, 1))
        klaus = resident(KLAUS, DORM + ":kitchen", at(19, 12), tile=(19, 3))
        maria._in_building = [KLAUS]
        maria.a_mem = mock.Mock()
        return maria, {MARIA: maria, KLAUS: klaus}

    NOT_A_SEEK = ("Klaus gelmeyince odasına dönüp bilgisayarda tek başına oyun oynuyor",
                  "Klaus'un bahsettiği makaleyi arıyor",
                  "Klaus'la birlikte mutfağa gidip tost yiyor")

    def test_no_case_on_the_name_is_no_seek(self):
        for desc in self.NOT_A_SEEK:
            self.assertFalse(pp._looks_for(KLAUS, desc), desc)
        self.assertFalse(pp._looks_for(MARIA, "Maria'nın önerdiği oyunu bulup kuruyor"))

    def test_the_seeks(self):
        for name, desc in ((MARIA, "Maria'yı arıyor, akşam yemeği için ona soracak"),
                           (KLAUS, "Klaus'un odasına gidip kapıyı çalıyor"),
                           (MARIA, SEEK), (KLAUS, "Klaus'a uğrayıp notları veriyor"),
                           (MARIA, "Maria'yı bulmaya gidiyor")):
            self.assertTrue(pp._looks_for(name, desc), desc)

    def test_maria_goes_to_her_own_room(self):
        maria, personas = self.maria_and_klaus()
        for desc in self.NOT_A_SEEK:
            self.assertIsNone(maria._named_nearby(desc, [], personas), desc)

    def test_a_knock_still_walks(self):
        maria, personas = self.maria_and_klaus()
        self.assertEqual(maria._named_nearby("Klaus'un odasına gidip kapıyı çalıyor", [],
                                             personas), KLAUS)


# --------------------------------------------------------------------------- 3. cancel

class ConfirmationIsNoCancellationTest(Town):
    """#3: "Planda değişiklik yok" and "Oyunu iptal etmeyelim" cancelled the game."""

    def cancels(self, line):
        _, klaus, _ = evening_three()
        klaus.scratch.curr_time = at(18, 57)
        return klaus._cancel_appointment(line, MARIA)

    def test_confirmations(self):
        for line in ("Planda değişiklik yok, yedide oradayım.",
                     "Başka planım yok, oyun hâlâ geçerli.",
                     "Oyunu iptal etmeyelim.", "Partide sorun yok.", "Film iptal değil.",
                     "Gelemeyeceğim diye korkuyordum ama geldim."):
            self.assertIsNone(self.cancels(line), line)

    def test_cancellations(self):
        for line in (NO_GAME, "Bu akşam gelemeyeceğim, kusura bakma.",
                     "Oyunu iptal edelim, çok yorgunum.",
                     "Oyunu iptal etmek zorunda kaldım."):
            self.assertIsNotNone(self.cancels(line), line)


# --------------------------------------------------------------------------- 4. order

class OrderedIsNotUnaskedTest(OwnerRegistry):
    """#4: run 17, ordered 17:14; the prompts 17:15-17:23 said "Siparişini henüz sormadın"."""

    def isabella_after_the_order(self):
        isa = resident(ISA, COUNTER, at(17, 16))
        isa.scratch.act_description = "tezgahın arkasında sandviç hazırlıyor"
        isa.scratch.job = {"owns": ["Hobbs Cafe"]}
        isa._in_room = [KLAUS]
        klaus = wallet(KLAUS, "masaya oturuyor", CAFE, at=at(17, 13))
        money.update(klaus, OWNERS)
        klaus.curr_time = at(17, 14)
        money.ordered(klaus, "Isabella, bir sandviç alabilir miyim?", ISA, OWNERS)
        talking(isa, KLAUS, [[KLAUS, "Isabella, bir sandviç alabilir miyim?", ISA],
                             [ISA, "Tabii, hemen hazırlıyorum.", KLAUS]])
        return isa

    def test_the_nearby_line_names_the_order(self):
        isa = self.isabella_after_the_order()
        text = cs.build_step_prompt(isa, [], [(KLAUS, "masada oturuyor", 6)], {})
        self.assertNotIn("Siparişini henüz sormadın", text)
        self.assertIn("17:14'te sandviç istedi", text)
        self.assertIn("zaten konuşuyorsunuz", text)

    def test_the_walk_up_names_it_too(self):
        isa = self.isabella_after_the_order()
        isa._approaching = KLAUS
        klaus = make_persona(KLAUS, (2, 1))
        isa.scratch.curr_tile = (1, 1)
        self.assertTrue(isa._approach_is_over({ISA: isa, KLAUS: klaus}, [(KLAUS, "x", 1)]))
        self.assertNotIn("siparişini henüz sormadın", isa._arrival_context)
        self.assertIn("17:14'te sandviç istedi", isa._arrival_context)


# --------------------------------------------------------------------------- 5. brought

class BroughtFoodIsOwnTest(OwnerRegistry):
    """#5: "evden getirdiği sandviçi yiyor" became "sandviçini bekliyor"."""

    def test_brought_food_is_eaten_and_free(self):
        for act in ("evden getirdiği sandviçi yiyor",
                    "termosundan getirdiği kahveyi yudumlayarak ders çalışıyor"):
            money._guests.clear()
            klaus = seated_klaus(at(12, 4))
            step(klaus, act)
            self.assertEqual(klaus.act_description, act)
            self.assertIsNone(money.waiting_caption(klaus))
            self.assertIsNone(money._guests["Hobbs Cafe"][KLAUS].get("blocked"), act)
            step(klaus, act)
            self.assertEqual(klaus.money, 500, act)
        self.assertLess(seated_klaus_fed(), 63.0)


def seated_klaus_fed():
    money._guests.clear()
    klaus = seated_klaus(at(12, 4))
    for _ in range(3):
        step(klaus, "evden getirdiği sandviçi yiyor")
    return klaus.needs["hunger"]


# --------------------------------------------------------------------------- 6. held

class HeldCaptionSurvivesAWalkTest(OwnerRegistry):
    """#6: a walk during the wait dropped held_caption; served, nothing restored "yiyor"."""

    def test_served_after_a_walk_eats(self):
        klaus = seated_klaus(at(12, 4))
        step(klaus, UNSERVED_SANDWICH)
        self.assertEqual(klaus.act_description, "sandviçini bekliyor")
        klaus.planned_path = [(3, 1), (4, 1)]
        step(klaus, "Isabella'nın yanına gidiyor")
        klaus.planned_path = []
        step(klaus, "sandviçini bekliyor")
        money.served(isabella("Klaus'un masasına sandviç götürüyor", at(12, 8)),
                     "Buyur Klaus, sandviçin.", KLAUS, OWNERS)
        step(klaus, "sandviçini bekliyor")
        self.assertEqual(klaus.act_description, UNSERVED_SANDWICH)


# --------------------------------------------------------------------------- 7. plot

class PlotHoldEndsTest(Town):
    """#7: an unasked evening slot held solo compaction until it ended (19:14-21:59)."""

    def client(self, p):
        client, patcher = client_for(p)
        self.addCleanup(patcher.stop)
        return client

    def test_after_the_start_it_compacts(self):
        maria = resident(MARIA, MARIA_ROOM, at(20, 30))
        maria.scratch.act_description = "odasında tek başına oyun oynuyor"
        maria.scratch.f_daily_schedule = [list(x) for x in MARIA_DAY]
        resident(KLAUS, "the Ville:Oak Hill College:library:library table", at(20, 30))
        self.assertTrue(self.client(maria)._compaction_due(131_561))

    def test_a_walk_caption_that_got_nowhere_compacts(self):
        isa = resident(ISA, COUNTER, at(14, 30))
        isa.scratch.act_description = "biraz hava almak için Johnson Park'a yürüyor"
        isa.scratch.act_address = PARK
        isa.scratch.act_start_time, isa.scratch.act_duration = at(14, 0), 60
        isa.scratch.planned_path, isa.scratch.on_site = [], False
        self.assertTrue(self.client(isa)._compaction_due(130_222))


# --------------------------------------------------------------------------- 8. nap

class SofaNapIsNoNightTest(Town):
    """#8: "koltukta uyuyakalıyor" 20 min at 21:30 dreamt and compacted."""

    def maria(self, when):
        s = make_persona(MARIA).scratch
        s.temperament = {"sleep_hours": [1, 9]}
        s.curr_time = when
        return s

    def test_a_short_doze_on_the_sofa(self):
        self.assertFalse(needs.is_night_sleep(self.maria(at(21, 30)),
                                              "koltukta uyuyakalıyor", 20))

    def test_in_bed_or_long(self):
        self.assertTrue(needs.is_night_sleep(self.maria(at(21, 30)),
                                             "yatağına uzanıp uyuyakalıyor", 20))
        self.assertTrue(needs.is_night_sleep(self.maria(at(21, 30)),
                                             "koltukta uyuyakalıyor", 60))


# --------------------------------------------------------------------------- 9. price

class InflectedLiraTest(OwnerRegistry):
    """#9: "Sandviç 25 liraya" was no price."""

    def test_inflected(self):
        for line in ("Sandviç 25 liraya.", "Sandviç için 25 lirayı kasaya bırak."):
            money._guests.clear()
            money._pending_income.clear()
            klaus = seated_klaus(at(12, 1))
            money.ordered(klaus, "Isabella, bir sandviç alabilir miyim?", ISA, OWNERS)
            money.served(isabella("tezgahta sandviç hazırlıyor", at(12, 2)), line, KLAUS, OWNERS)
            money.served(isabella("Klaus'un masasına sandviç götürüyor", at(12, 5)),
                         "Buyur Klaus, sandviçin.", KLAUS, OWNERS)
            self.assertEqual(klaus.money, 475, line)


# --------------------------------------------------------------------------- 10. group

class GroupLineCancelsOnlyTheAddresseeTest(Town):
    """#10: a cancel line to nobody in particular cancelled every hearer's meeting."""

    def test_only_to_me(self):
        maria, _, isa = evening_three()
        isa.scratch.curr_time = at(18, 57)
        isa._hear_social([[MARIA, "Bu gece oyun yok, belki yarın.", None]])
        door = [a for a in isa.scratch.appointments if a["with"] == MARIA]
        self.assertFalse(door[0].get("cancelled"))
        isa._hear_social([[MARIA, "Bu gece oyun yok, belki yarın.", ISA]])
        self.assertTrue(door[0].get("cancelled"))


if __name__ == "__main__":
    import unittest
    unittest.main()
