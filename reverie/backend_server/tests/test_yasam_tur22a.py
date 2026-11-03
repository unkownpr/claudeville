"""Regression tests for the run-18 review (hakem-kosu18, top-8 #1, #2, #4, #6 and two
"Daily rhythm" bads): a thanks billed as a meal, a filter coffee billed 85 TL, a
40-second exit resetting the guest, lying in bed at fatigue 100 never sleep, a snack
being prepared eaten and a toilet caption naming the toilet it no longer walks to.
The sentences are the run's own. No real Claude calls."""

import contextlib
import io
from types import SimpleNamespace as N
from unittest import mock

from persona import money, needs
from tests.test_persona import make_persona
from tests.test_yasam_tur9a import CAFE, ISA, KLAUS, OWNERS, SEC
from tests.test_yasam_tur14a import TREE, Line, at
from tests.test_yasam_tur16a import OwnerRegistry
from tests.test_yasam_tur20a import isabella, seated_klaus
from tests.test_yasam_tur20b import decide

LIBRARY = "the Ville:Oak Hill College:library:library table"


def guest_entry(name=KLAUS):
    return (money._guests.get("Hobbs Cafe") or {}).get(name)


# --------------------------------------------------------------------------- 1. thanks

class ThanksIsNoServingTest(OwnerRegistry):
    """#1: 12:28 "Bardağı getirdin, sağ ol Klaus" billed Klaus 60 TL for a meal."""

    def test_the_guest_bringing_the_cup_back(self):
        isa = isabella("Maria'nın tostunu mutfak ocağında hazırlıyor", at(12, 28))
        money.update(isa, OWNERS)
        klaus = seated_klaus(at(12, 20))
        money.served(isa, "Bardağı getirdin, sağ ol Klaus. Maria'nın tostunu bitirince "
                          "sana bir şey daha bakarım.", KLAUS)
        self.assertEqual(klaus.money, 500)
        self.assertIsNone(guest_entry()["served"])
        self.assertFalse(getattr(isa, "servings", None))

    def test_nothing_named_nothing_ordered_is_not_billed(self):
        isa = isabella("tezgâhın arkasında bekliyor", at(12, 28))
        money.update(isa, OWNERS)
        klaus = seated_klaus(at(12, 20))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            money.served(isa, "Buyur Klaus, afiyet olsun.", KLAUS)
        self.assertEqual(klaus.money, 500)
        self.assertIn("not billed", out.getvalue())

    def test_the_cup_with_the_order_bills_the_order(self):
        isa = isabella("tezgâhın arkasında bekliyor", at(12, 28))
        money.update(isa, OWNERS)
        klaus = seated_klaus(at(12, 20))
        money.ordered(klaus, "Bir filtre kahve alabilir miyim?", ISA)
        money.served(isa, "Buyur Klaus, bardağın.", KLAUS)
        self.assertEqual(klaus.money, 475)

    def test_the_owner_bringing_it_still_serves(self):
        isa = isabella("tezgâhın arkasında bekliyor", at(12, 28))
        money.update(isa, OWNERS)
        klaus = seated_klaus(at(12, 20))
        money.served(isa, "Sandviçini getirdim Klaus, afiyet olsun.", KLAUS)
        self.assertEqual(klaus.money, 440)


# --------------------------------------------------------------------------- 2. filtre

class FilterCoffeeTest(OwnerRegistry):
    """#2: 16:15 "Buyur Klaus, yumuşak filtre" + "kahveyi götürüyor" billed 60 + 25."""

    LINE = "Buyur Klaus, yumuşak filtre. Bardağı masada bırakma, söz."
    ACT = "Klaus'un masasına yumuşak filtre kahveyi götürüyor"

    def test_how_a_coffee_is_had_is_a_coffee(self):
        for text in ("Buyur Klaus, yumuşak filtre", "Klaus sade", "Maria şekerli",
                     "az sütlü"):
            self.assertEqual(money._things(text), ["coffee"], text)
        self.assertEqual(money._things("şekerli kurabiye"), ["a snack"])
        self.assertEqual(money._things("sadece uğradım"), [])

    def test_line_then_action_is_one_coffee(self):
        klaus = seated_klaus(at(16, 10))
        isa = isabella(self.ACT, at(16, 15))
        money.served(isa, self.LINE, KLAUS)
        money.update(isa, OWNERS)
        self.assertEqual(klaus.money, 475)

    def test_action_then_line_is_one_coffee(self):
        klaus = seated_klaus(at(16, 10))
        isa = isabella(self.ACT, at(16, 15))
        money.update(isa, OWNERS)
        money.served(isa, self.LINE, KLAUS)
        self.assertEqual(klaus.money, 475)


# --------------------------------------------------------------------------- 4. exit

class ShortExitKeepsTheGuestTest(OwnerRegistry):
    """#4: 11:52:00 out to the library, 11:52:40 back for a coffee from the counter;
    11:57-12:10 "kahvesini bekliyor" with the coffee he took himself."""

    def served_klaus(self):
        isa = isabella("tezgâhın arkasında bekliyor", at(11, 30))
        money.update(isa, OWNERS)
        klaus = seated_klaus(at(11, 30))
        money.served(isa, "Buyur Klaus, kahven hazır.", KLAUS)
        self.assertEqual(klaus.money, 475)
        return klaus

    def go(self, s, when, act, address, walking):
        s.curr_time, s.act_description, s.act_address = when, act, address
        s.planned_path, s.on_site = ([(1, 1)], False) if walking else ([], True)
        money.update(s, OWNERS)

    def test_forty_seconds_out_and_back(self):
        klaus = self.served_klaus()
        self.go(klaus, at(11, 52), "kafeden çıkıp kütüphaneye yürüyor", LIBRARY, True)
        self.go(klaus, at(11, 52) + 40 * SEC,
                "tezgâhtan ikinci bir filtre kahve alıp masasına dönüyor", CAFE, True)
        self.go(klaus, at(11, 57), "masasında kahvesini yudumlayıp notlarını okuyor", CAFE,
                False)
        self.assertEqual(klaus.act_description,
                         "masasında kahvesini yudumlayıp notlarını okuyor")
        self.assertEqual(guest_entry()["since"], at(11, 30))
        self.assertEqual(klaus.money, 475)

    def test_away_long_is_a_new_visit(self):
        klaus = self.served_klaus()
        self.go(klaus, at(11, 52), "kafeden çıkıp kütüphaneye yürüyor", LIBRARY, True)
        self.go(klaus, at(12, 10), "masaya oturuyor", CAFE, False)
        self.assertEqual(guest_entry()["since"], at(12, 10))
        self.assertIsNone(guest_entry()["served"])

    def test_away_the_owner_does_not_see_him_waiting(self):
        isa = isabella("tezgâhın arkasında bekliyor", at(11, 30))
        klaus = seated_klaus(at(11, 30))
        self.go(klaus, at(11, 52), "kafeden çıkıp kütüphaneye yürüyor", LIBRARY, True)
        self.assertEqual(money.unserved(isa, OWNERS), [])

    def test_a_coffee_taken_at_the_counter_on_the_way_back(self):
        money.update(isabella("tezgâhın arkasında bekliyor", at(16, 0)), OWNERS)
        klaus = seated_klaus(at(16, 0))
        self.go(klaus, at(16, 2), "tezgâhtan bir filtre kahve alıp masasına dönüyor", CAFE,
                True)
        self.go(klaus, at(16, 3), "masasında kahvesini yudumluyor", CAFE, False)
        self.assertEqual(klaus.act_description, "masasında kahvesini yudumluyor")
        self.assertEqual(klaus.money, 475)


# --------------------------------------------------------------------------- 6. bed

class LyingInBedExhaustedIsSleepTest(OwnerRegistry):
    """#6: Klaus (sleep 23-07) 22:02-23:00 "yatağına uzanıyor ve dinleniyor" at fatigue
    94->100: no sleep, no dream."""

    ACT = "yatağına uzanıyor ve dinleniyor"

    def klaus(self, when, fatigue):
        return N(name=KLAUS, curr_time=when, needs_time=when, act_description=self.ACT,
                 act_address="the Ville:Dorm for Oak Hill College:Klaus Mueller's room:bed",
                 temperament={"sleep_hours": [23, 7]}, planned_path=[], on_site=True,
                 needs={"hunger": 30.0, "fatigue": fatigue, "bladder": 10.0},
                 needs_alerted=set())

    def test_late_and_exhausted_in_bed_is_the_night(self):
        s = self.klaus(at(22, 2), 94.0)
        self.assertTrue(needs.is_asleep(s, self.ACT))
        # Resting rests the body; the night (dream, compaction) is the real sleep: run 22,
        # 21:57 "yatağına uzanıp ... dinleniyor" dreamt an hour early (B29a, hakem-kosu22 #8)
        self.assertFalse(needs.is_night_sleep(s, self.ACT, 60))
        self.assertTrue(needs.is_night_sleep(s, "yatağına uzanıp gözlerini kapatıyor", 60))

    def test_rested_or_by_day_or_awake_in_bed_is_not(self):
        self.assertFalse(needs.is_night_sleep(self.klaus(at(22, 2), 50.0), self.ACT, 60))
        self.assertFalse(needs.is_night_sleep(self.klaus(at(15, 0), 94.0), self.ACT, 30))
        self.assertFalse(needs.is_night_sleep(self.klaus(at(22, 47), 94.0),
                                              "yatağında telefonuna bakıp dinleniyor", 60))
        self.assertFalse(needs.is_night_sleep(self.klaus(at(22, 2), 94.0),
                                              "yatağını düzeltip dinleniyor", 60))

    def test_asleep_stays_asleep_as_fatigue_falls(self):
        s = self.klaus(at(22, 2), 94.0)
        needs.update(s)
        s.curr_time = at(22, 42)
        needs.update(s)
        self.assertLess(s.needs["fatigue"], needs.CRITICAL)
        self.assertTrue(needs.is_asleep(s))
        s.curr_time = at(22, 42) + 24 * 60 * SEC * 60  # the next evening, rested
        self.assertFalse(needs.is_asleep(s))


# --------------------------------------------------------------------------- snack

class PreparingASnackIsNotEatingTest(OwnerRegistry):
    """13:23 "hafif bir atıştırmalık hazırlıyor" fed Isabella 44->22 while preparing."""

    def test_the_noun_is_not_the_verb(self):
        self.assertIsNone(needs.hunger_kind("hafif bir atıştırmalık hazırlıyor"))
        self.assertIsNone(needs.hunger_kind("tezgâhta atıştırmalıklarını düzenliyor"))
        self.assertEqual(needs.hunger_kind("kurabiye atıştırıyor"), "snack")
        self.assertEqual(needs.hunger_kind("atıştırmalığını yiyor"), "snack")
        self.assertEqual(needs.hunger_kind("tezgâhta biraz atıştırıp kitap okuyor"), "snack")


# --------------------------------------------------------------------------- toilet words

class ToiletCaptionFollowsTheAddressTest(OwnerRegistry):
    """10:58 "yurttaki doğu tuvaletine yürüyor" while the address was the cafe bathroom
    (_nearest_toilet rewrote the place, not the words)."""

    CAFE_WC = "w:Hobbs Cafe:cafe bathroom:toilet"
    DORM_WC = "w:dorm:east bathroom:toilet"

    def test_the_words_follow(self):
        cases = (
            ("acele ediyor, yurttaki doğu tuvaletine yürüyor", self.DORM_WC, self.CAFE_WC,
             "acele ediyor, kafenin tuvaletine yürüyor"),
            ("kütüphaneden çıkıp Hobbs Cafe'nin tuvaletine gidiyor", self.CAFE_WC,
             self.DORM_WC, "kütüphaneden çıkıp yurdun tuvaletine gidiyor"),
            ("yurdun erkek banyosuna gidiyor", "w:Dorm for Oak Hill College:man's bathroom:toilet",
             self.CAFE_WC, "kafenin banyosuna gidiyor"),
            ("kafedeki tuvalette ihtiyacını gideriyor", self.CAFE_WC, self.DORM_WC,
             "yurdun tuvaletinde ihtiyacını gideriyor"),
        )
        for desc, old, new, want in cases:
            self.assertEqual(needs.toilet_caption(desc, old, new), want, desc)

    def test_no_place_words_or_same_address_unchanged(self):
        self.assertEqual(needs.toilet_caption("tuvalete gidiyor", self.DORM_WC, self.CAFE_WC),
                         "tuvalete gidiyor")
        self.assertEqual(needs.toilet_caption("gitmek için kafenin tuvaletine yürüyor",
                                              self.CAFE_WC, self.CAFE_WC),
                         "gitmek için kafenin tuvaletine yürüyor")

    def test_the_step_rewrites_the_caption(self):
        p = make_persona(KLAUS, (20, 0))
        p.s_mem = N(tree=TREE)
        s = p.scratch
        s.curr_time, s.living_area = at(10, 50), "w:dorm:Klaus Mueller's room"
        s.f_daily_schedule = [["Hobbs Cafe'de çalışıyor", 11 * 60], ["okuyor", 60]]
        with mock.patch("persona.persona.cli"):
            p._process_step_response(
                decide("acele ediyor, yurttaki doğu tuvaletine yürüyor", "dorm",
                       "east bathroom", "toilet", emoji="🚶"), Line(), {}, [])
        self.assertEqual(s.act_address, self.CAFE_WC)
        self.assertEqual(s.act_description, "acele ediyor, kafenin tuvaletine yürüyor")


if __name__ == "__main__":
    import unittest
    unittest.main()
